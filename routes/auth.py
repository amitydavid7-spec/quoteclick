"""Registration, login and logout."""
from __future__ import annotations

import re
import time
from collections import defaultdict

from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from db import get_db
from helpers import now_iso, safe_next_url
from security import client_ip, rate_limited, rotate_csrf_token

bp = Blueprint("auth", __name__)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
_DUMMY_HASH = generate_password_hash("quoteclick-timing-protection")

# Best-effort in-memory throttling for repeated failed logins.
_FAILED_LOGINS: dict[str, list[float]] = defaultdict(list)
_MAX_FAILURES = 12
_FAILURE_WINDOW = 300


def _login_key(email: str) -> str:
    return f"{client_ip()}:{email.lower()}"


def _too_many_failures(key: str) -> bool:
    now = time.time()
    attempts = [t for t in _FAILED_LOGINS[key] if now - t < _FAILURE_WINDOW]
    _FAILED_LOGINS[key] = attempts
    return len(attempts) >= _MAX_FAILURES


def _start_session(user_id: int) -> None:
    session.clear()
    session.permanent = True
    session["user_id"] = user_id
    rotate_csrf_token()


def _normalize_email(value: str) -> str:
    return (value or "").strip().lower()


@bp.route("/register", methods=["GET", "POST"])
def register():
    if g.get("user") is not None:
        return redirect(url_for("main.dashboard"))

    form = {"full_name": "", "email": ""}
    error = None

    if request.method == "POST":
        form["full_name"] = " ".join((request.form.get("full_name") or "").split())[:80]
        form["email"] = _normalize_email(request.form.get("email", ""))
        password = request.form.get("password", "")
        password_confirm = request.form.get("password_confirm", "")

        if (rate_limited("register-ip", client_ip(), 10, 3600)
                or rate_limited("register-all", "*", 100, 3600)):
            return render_template("auth/register.html", form=form, next=request.args.get("next", ""),
                                   error="יותר מדי ניסיונות הרשמה. נסו שוב בעוד שעה."), 429
        if len(form["full_name"]) > 0 and len(form["full_name"]) < 2:
            error = "השם המלא קצר מדי."
        elif not EMAIL_RE.match(form["email"]) or len(form["email"]) > 254:
            error = "יש להזין כתובת אימייל תקינה."
        elif len(password) < 8:
            error = "הסיסמה חייבת להכיל לפחות 8 תווים."
        elif len(password) > 128:
            error = "הסיסמה ארוכה מדי."
        elif password != password_confirm:
            error = "הסיסמאות אינן תואמות."
        else:
            db = get_db()
            existing = db.execute("SELECT id FROM users WHERE email = ?", (form["email"],)).fetchone()
            if existing is not None:
                error = "כתובת האימייל הזו כבר רשומה. נסו להתחבר."
            else:
                cur = db.execute(
                    """
                    INSERT INTO users (email, password_hash, full_name, plan, created_at)
                    VALUES (?, ?, ?, 'free', ?)
                    """,
                    (form["email"], generate_password_hash(password), form["full_name"], now_iso()),
                )
                db.commit()
                _start_session(cur.lastrowid)
                flash("החשבון נוצר בהצלחה! קיבלתם 2 הצעות מחיר חינם במיוחד בשבילכם.", "success")
                next_target = safe_next_url(request.args.get("next"), fallback="quotes.new_quote")
                return redirect(next_target)

    return render_template("auth/register.html", form=form, error=error, next=request.args.get("next", ""))


@bp.route("/login", methods=["GET", "POST"])
def login():
    if g.get("user") is not None:
        return redirect(url_for("main.dashboard"))

    email = ""
    error = None
    next_target = request.values.get("next", "")

    if request.method == "POST":
        email = _normalize_email(request.form.get("email", ""))
        password = request.form.get("password", "")
        key = _login_key(email)

        if (_too_many_failures(key) or rate_limited("login-ip", client_ip(), 50, 900)
                or rate_limited("login-email", email, 30, 900)):
            error = "יותר מדי ניסיונות התחברות. המתינו חמש דקות ונסו שוב."
        elif not email or not password:
            error = "יש להזין אימייל וסיסמה."
        else:
            row = get_db().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
            stored_hash = row["password_hash"] if row is not None else _DUMMY_HASH
            password_ok = check_password_hash(stored_hash, password)
            if row is None or not password_ok:
                _FAILED_LOGINS[key].append(time.time())
                error = "האימייל או הסיסמה אינם נכונים."
            else:
                _FAILED_LOGINS.pop(key, None)
                _start_session(row["id"])
                flash("התחברתם בהצלחה. טוב לראות אתכם שוב!", "success")
                return redirect(safe_next_url(next_target, fallback="main.dashboard"))

    return render_template("auth/login.html", email=email, error=error, next=next_target)


@bp.post("/logout")
def logout():
    session.clear()
    flash("התנתקתם בהצלחה. מחכים לכם בחזרה!", "info")
    return redirect(url_for("main.landing"))
