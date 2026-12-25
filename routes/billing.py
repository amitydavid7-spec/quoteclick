"""Pro upgrade page and coupon redemption."""
from __future__ import annotations

from flask import Blueprint, current_app, flash, g, make_response, redirect, render_template, request, url_for

from db import get_db
from helpers import add_days_iso, format_date, is_pro, now_iso, parse_iso, utcnow
from routes.paddle import CHECKOUT_CSP, checkout_config
from security import login_required

bp = Blueprint("billing", __name__)


@bp.get("/upgrade")
@login_required
def upgrade():
    reason = request.args.get("reason", "")
    paddle = checkout_config()
    response = make_response(render_template("upgrade.html", reason=reason, paddle=paddle))
    if paddle:
        response.headers["Content-Security-Policy"] = CHECKOUT_CSP
    return response


@bp.post("/billing/redeem")
@login_required
def redeem():
    code = (request.form.get("code") or "").strip().upper()
    if not code:
        flash("יש להזין קוד קופון.", "error")
        return redirect(url_for("billing.upgrade", _anchor="coupon"))

    db = get_db()
    try:
        db.execute("BEGIN IMMEDIATE")
        coupon = db.execute("SELECT * FROM coupons WHERE code = ?", (code,)).fetchone()
        if coupon is None or not coupon["active"]:
            db.rollback()
            flash("קוד הקופון אינו תקין. בדקו שהקלידו אותו נכון.", "error")
            return redirect(url_for("billing.upgrade", _anchor="coupon"))

        expires_at = parse_iso(coupon["expires_at"])
        if expires_at is not None and expires_at <= utcnow():
            db.rollback()
            flash("תוקף קוד הקופון פג. יש להזין קוד אחר.", "error")
            return redirect(url_for("billing.upgrade", _anchor="coupon"))

        if coupon["used_count"] >= coupon["max_uses"]:
            db.rollback()
            flash("קוד הקופון כבר מוצה במלואו.", "error")
            return redirect(url_for("billing.upgrade", _anchor="coupon"))

        already = db.execute(
            "SELECT 1 FROM coupon_redemptions WHERE coupon_id = ? AND user_id = ?",
            (coupon["id"], g.user["id"]),
        ).fetchone()
        if already is not None:
            db.rollback()
            flash("כבר מימשתם את קוד הקופון הזה בעבר.", "error")
            return redirect(url_for("billing.upgrade", _anchor="coupon"))

        user = db.execute("SELECT * FROM users WHERE id = ?", (g.user["id"],)).fetchone()
        base = user["pro_until"] if is_pro(user) else None
        new_until = add_days_iso(base, coupon["days"])

        db.execute(
            "UPDATE users SET plan = 'pro', pro_until = ? WHERE id = ?",
            (new_until, g.user["id"]),
        )
        db.execute(
            "INSERT INTO coupon_redemptions (coupon_id, user_id, redeemed_at) VALUES (?, ?, ?)",
            (coupon["id"], g.user["id"], now_iso()),
        )
        db.execute("UPDATE coupons SET used_count = used_count + 1 WHERE id = ?", (coupon["id"],))
        db.commit()
    except Exception:
        db.rollback()
        current_app.logger.exception("Coupon redemption failed")
        flash("לא הצלחנו לממש את הקוד כרגע. נסו שוב בעוד רגע.", "error")
        return redirect(url_for("billing.upgrade", _anchor="coupon"))

    flash(f"מעולה! מנוי Pro נפתח בחשבונכם בתוקף עד {format_date(new_until)}. עכשיו אפשר ליצור הצעות ללא הגבלה.", "success")
    return redirect(url_for("main.dashboard"))
