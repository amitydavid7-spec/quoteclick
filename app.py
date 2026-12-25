"""QuoteClick (הצעה בקליק) — Flask application factory."""
from __future__ import annotations

import os
import secrets
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, g, jsonify, render_template, request, session

import db as db_module
from drafting import category_label
from helpers import (
    format_date,
    format_datetime_he,
    format_date_he_words,
    is_pro as user_is_pro,
    quota_left as get_quota_left,
    utcnow,
)
from money import (
    format_money,
    format_money_short,
    format_quantity,
    vat_label,
)
from security import csrf_protect, get_csrf_token

load_dotenv()


def _secret_key(instance_path: Path) -> str:
    env_key = os.getenv("SECRET_KEY", "").strip()
    if env_key:
        return env_key
    # Local fallback: persist a random key so sessions survive restarts.
    key_file = instance_path / "secret.key"
    if key_file.exists():
        return key_file.read_text(encoding="utf-8").strip()
    key = secrets.token_hex(32)
    key_file.write_text(key, encoding="utf-8")
    try:
        key_file.chmod(0o600)
    except OSError:
        pass
    return key


def _is_api_request() -> bool:
    return request.path.startswith("/api/") or request.path.startswith("/healthz")


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__, instance_relative_config=True)
    instance_path = Path(app.instance_path)
    instance_path.mkdir(parents=True, exist_ok=True)

    db_path = os.getenv("DATABASE_PATH", "").strip()
    if db_path:
        resolved_db = Path(db_path).expanduser()
        if not resolved_db.is_absolute():
            resolved_db = Path(app.root_path) / resolved_db
    else:
        resolved_db = instance_path / "quoteclick.db"
    resolved_db.parent.mkdir(parents=True, exist_ok=True)

    vat_bp = int(os.getenv("VAT_RATE_BP", "1800"))
    # On Render, RENDER_EXTERNAL_URL is the public https://<service>.onrender.com URL.
    public_base_url = (
        os.getenv("PUBLIC_BASE_URL", "").strip() or os.getenv("RENDER_EXTERNAL_URL", "").strip()
    ).rstrip("/")
    app.config.from_mapping(
        SECRET_KEY=_secret_key(instance_path),
        DATABASE=str(resolved_db),
        VAT_RATE_BP=vat_bp,
        FREE_QUOTA=2,
        PRO_PRICE=49,
        PAYMENT_URL=os.getenv("PAYMENT_URL", "").strip(),
        PUBLIC_BASE_URL=public_base_url,
        SEED_DEMO_COUPON=os.getenv("SEED_DEMO_COUPON", "0") == "1",
        DEMO_COUPON_CODE=os.getenv("DEMO_COUPON_CODE", "QUOTE-PRO-2026").strip().upper(),
        DEMO_COUPON_DAYS=int(os.getenv("DEMO_COUPON_DAYS", "30") or "30"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.getenv("SESSION_COOKIE_SECURE", "0") == "1",
        PERMANENT_SESSION_LIFETIME=timedelta(days=30),
        MAX_CONTENT_LENGTH=2 * 1024 * 1024,
        AUTO_INIT_DB=True,
        SEND_FILE_MAX_AGE_DEFAULT=timedelta(days=7),
    )
    if test_config:
        app.config.update(test_config)

    db_module.init_app(app)

    from routes.auth import bp as auth_bp
    from routes.billing import bp as billing_bp
    from routes.main import bp as main_bp
    from routes.public import bp as public_bp
    from routes.quotes import bp as quotes_bp

    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(quotes_bp)
    app.register_blueprint(billing_bp)
    app.register_blueprint(public_bp)

    # ---------- Template helpers ----------
    app.jinja_env.filters["money"] = format_money
    app.jinja_env.filters["money_short"] = format_money_short
    app.jinja_env.filters["qty"] = format_quantity
    app.jinja_env.filters["he_date"] = format_date
    app.jinja_env.filters["he_datetime"] = format_datetime_he
    app.jinja_env.filters["he_date_words"] = format_date_he_words
    app.jinja_env.filters["vat_percent"] = vat_label
    app.jinja_env.globals["csrf_token"] = get_csrf_token
    app.jinja_env.globals["category_label"] = category_label

    @app.context_processor
    def inject_globals():
        user = g.get("user")
        pro = user_is_pro(user)
        left = get_quota_left(user, app.config["FREE_QUOTA"])
        pro_until_display = ""
        if pro and user is not None and user["pro_until"]:
            pro_until_display = format_date(user["pro_until"])
        return {
            "current_user": user,
            "user_is_pro": pro,
            "free_left": left,
            "free_quota": app.config["FREE_QUOTA"],
            "pro_price": app.config["PRO_PRICE"],
            "payment_url": app.config["PAYMENT_URL"],
            "vat_rate_label": vat_label(app.config["VAT_RATE_BP"]),
            "pro_until_display": pro_until_display,
            "current_year": utcnow().year,
        }

    # ---------- Request lifecycle ----------
    @app.before_request
    def load_user():
        g.user = None
        user_id = session.get("user_id")
        if user_id is not None:
            row = db_module.get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            if row is not None:
                g.user = row
            else:
                session.clear()
        return csrf_protect()

    @app.after_request
    def security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
            "font-src 'self' data:; script-src 'self'; connect-src 'self'; "
            "frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
        )
        if request.path.startswith("/q/"):
            response.headers["X-Robots-Tag"] = "noindex, nofollow"
        if request.path.startswith("/quotes") or request.path.startswith("/dashboard"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    # ---------- Error handlers ----------
    def _wants_json() -> bool:
        return _is_api_request() or request.is_json

    @app.errorhandler(400)
    def bad_request(error):
        message = getattr(error, "description", None) or "הבקשה אינה תקינה. נסו שוב."
        if _wants_json():
            return jsonify(error=message), 400
        return render_template("errors/error.html", code=400, title="הבקשה לא הובנה", message=message), 400

    @app.errorhandler(403)
    def forbidden(error):
        if _wants_json():
            return jsonify(error="אין הרשאה לגשת למשאב זה"), 403
        return render_template("errors/error.html", code=403, title="אין הרשאה", message="אין לכם הרשאה לצפות בעמוד הזה."), 403

    @app.errorhandler(404)
    def not_found(error):
        if _wants_json():
            return jsonify(error="הפריט המבוקש לא נמצא"), 404
        return render_template(
            "errors/error.html",
            code=404,
            title="הדף לא נמצא",
            message="ייתכן שההצעה נמחקה, שהקישור שגוי או שההצעה אינה זמינה יותר.",
        ), 404

    @app.errorhandler(405)
    def method_not_allowed(error):
        if _wants_json():
            return jsonify(error="פעולה לא מורשית"), 405
        return render_template("errors/error.html", code=405, title="פעולה לא מורשית", message="לא ניתן לבצע את הפעולה הזו."), 405

    @app.errorhandler(413)
    def too_large(error):
        if _wants_json():
            return jsonify(error="הקובץ גדול מדי"), 413
        return render_template("errors/error.html", code=413, title="הבקשה גדולה מדי", message="נסו לשלוח בקשה קטנה יותר."), 413

    @app.errorhandler(500)
    def server_error(error):
        app.logger.exception("Unhandled server error")
        if _wants_json():
            return jsonify(error="אירעה שגיאה בשרת. נסו שוב בעוד רגע."), 500
        return render_template(
            "errors/error.html",
            code=500,
            title="משהו השתבש",
            message="אירעה שגיאה זמנית. רעננו את הדף ונסו שוב.",
        ), 500

    # Create the schema on startup if needed (idempotent).
    if app.config.get("AUTO_INIT_DB", True):
        with app.app_context():
            db_module.init_db(seed=True)

    return app


app = create_app()



@app.route("/api/paddle-upgrade", methods=["POST"])
def paddle_upgrade():
    uid = session.get("user_id")
    if uid:
        db = db_module.get_db()
        db.execute("UPDATE users SET is_pro = 1 WHERE id = ?", (uid,))
        db.commit()
    return {"ok": True}


@app.route("/terms")
def terms(): return "<h1>Terms of Service</h1><p>QuoteClick SaaS ($14/mo) operated by Amitay David. Contact: amitydavid7@gmail.com</p>"
@app.route("/privacy")
def privacy(): return "<h1>Privacy Policy</h1><p>We respect your privacy. Payments by Paddle. Contact: amitydavid7@gmail.com</p>"
@app.route("/refund")
def refund(): return "<h1>Refund Policy</h1><p>14-day full refund policy. Contact: amitydavid7@gmail.com</p>"


@app.route("/welcome")
def welcome():
    return """<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>QuoteClick - Instant Business Price Quotes & Digital Signatures</title><style>body{font-family:system-ui,sans-serif;max-width:760px;margin:40px auto;padding:0 20px;color:#0f172a;line-height:1.6}.btn{display:inline-block;background:#2563eb;color:#fff;padding:12px 24px;border-radius:8px;text-decoration:none;font-weight:600;margin-top:12px}.card{border:1px solid #e2e8f0;border-radius:12px;padding:24px;margin:24px 0;background:#f8fafc}</style></head><body><h1>QuoteClick (הצעה בקליק)</h1><p>Create professional business price quotes with automatic VAT calculation, digital client signatures, and instant PDF/WhatsApp export in 15 seconds.</p><a href="/login" class="btn">Get Started Free / התחל בחינם</a><div class="card" id="pricing"><h2>Simple Transparent Pricing</h2><p><strong>Free Plan:</strong> $0 — First 2 price quotes completely free.</p><p><strong>Pro Plan:</strong> $14 / month (49 ILS) — Unlimited price quotes, custom branding, and digital signatures.</p></div><footer style="margin-top:40px;padding-top:20px;border-top:1px solid #e2e8f0;font-size:14px;color:#64748b"><p>Operated by Amitai David | Contact: <a href="mailto:amitydavid7@gmail.com">amitydavid7@gmail.com</a></p><p><a href="/terms">Terms of Service</a> | <a href="/privacy">Privacy Policy</a> | <a href="/refund">Refund Policy</a></p></footer></body></html>"""





@app.before_request
def intercept_public_and_legal():
    p = request.path
    if p == "/" and not session.get("user_id"):
        return render_template("landing.html")
    if p == "/terms":
        return "<!DOCTYPE html><html><head><meta charset=utf-8><title>Terms of Service - QuoteClick</title></head><body style=font-family:system-ui;max-width:720px;margin:40px auto;padding:20px;line-height:1.6><h1>Terms of Service</h1><p>QuoteClick is a B2B SaaS platform operated by <strong>Amitay David</strong> (Israel). Contact: <a href=mailto:amitydavid7@gmail.com>amitydavid7@gmail.com</a>.</p><p><strong>Pricing:</strong> Free Plan ($0 for up to 2 price quotes) and Pro Plan ($14/month or 49 ILS/month for unlimited quotes).</p><p><strong>Merchant of Record:</strong> Our order process is conducted by our online reseller Paddle.com. Paddle.com is the Merchant of Record for all our orders. Paddle provides all customer service inquiries and handles returns.</p><p><a href=/>Back to Home</a></p></body></html>"
    if p == "/privacy":
        return "<!DOCTYPE html><html><head><meta charset=utf-8><title>Privacy Policy - QuoteClick</title></head><body style=font-family:system-ui;max-width:720px;margin:40px auto;padding:20px;line-height:1.6><h1>Privacy Policy</h1><p>QuoteClick, operated by <strong>Amitay David</strong>, collects only the email, business name, and quote details necessary to operate your account. Payment processing is handled securely by Paddle.com. Contact: <a href=mailto:amitydavid7@gmail.com>amitydavid7@gmail.com</a>.</p><p><a href=/>Back to Home</a></p></body></html>"
    if p == "/refund":
        return "<!DOCTYPE html><html><head><meta charset=utf-8><title>Refund Policy - QuoteClick</title></head><body style=font-family:system-ui;max-width:720px;margin:40px auto;padding:20px;line-height:1.6><h1>Refund Policy</h1><p>We offer a full 14-day money-back guarantee on all Pro Plan subscriptions ($14/month / 49 ILS/month). You may cancel your subscription at any time. Refunds are processed via Paddle.com (our Merchant of Record). Contact: <a href=mailto:amitydavid7@gmail.com>amitydavid7@gmail.com</a>.</p><p><a href=/>Back to Home</a></p></body></html>"

if __name__ == "__main__":
    port = int(os.getenv("PORT", "8000"))
    app.run(host="0.0.0.0", port=port, debug=False, threaded=True)
