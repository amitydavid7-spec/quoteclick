"""Session, CSRF and authentication helpers."""
from __future__ import annotations

import hmac
import secrets
from functools import wraps

from flask import abort, current_app, flash, g, jsonify, redirect, request, session, url_for

from helpers import quota_left, safe_next_url


def get_csrf_token() -> str:
    token = session.get("_csrf")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf"] = token
    return token


def rotate_csrf_token() -> str:
    token = secrets.token_urlsafe(32)
    session["_csrf"] = token
    return token


def csrf_protect():
    """Validate the CSRF token on every state-changing request."""
    if request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
        return None
    expected = session.get("_csrf")
    provided = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token")
    if not expected or not provided or not hmac.compare_digest(str(expected), str(provided)):
        if request.path.startswith("/api/") or request.is_json:
            return jsonify(error="פג תוקף החיבור. רעננו את הדף ונסו שוב."), 400
        abort(400, description="פג תוקף החיבור. רעננו את הדף ונסו שוב.")
    return None


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.get("user") is None:
            if request.path.startswith("/api/"):
                return jsonify(error="נדרשת התחברות"), 401
            flash("יש להתחבר כדי להמשיך.", "info")
            next_url = request.full_path.rstrip("?") if request.method == "GET" else None
            return redirect(url_for("auth.login", next=next_url) if next_url else url_for("auth.login"))
        return view(*args, **kwargs)

    return wrapped


def require_quote_creation_allowed(view):
    """Block creating a new quote once the free quota is used up."""

    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.get("user") is None:
            return login_required(view)(*args, **kwargs)
        left = quota_left(g.user, current_app.config["FREE_QUOTA"])
        if left is not None and left <= 0:
            if request.path.startswith("/api/"):
                return jsonify(error="ההצעות החינמיות הסתיימו. שדרגו ל-Pro כדי להמשיך.", upgrade_url=url_for("billing.upgrade")), 402
            flash("ההצעות החינמיות הסתיימו. שדרגו ל-Pro כדי ליצור הצעות נוספות.", "warning")
            return redirect(url_for("billing.upgrade", reason="limit"))
        return view(*args, **kwargs)

    return wrapped


def redirect_next(target: str | None):
    return redirect(safe_next_url(target))
