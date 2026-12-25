"""Public landing pages, dashboard and health check."""
from __future__ import annotations

from flask import Blueprint, g, jsonify, redirect, render_template, url_for

from db import get_db
from security import login_required

bp = Blueprint("main", __name__)


@bp.get("/")
def landing():
    if g.get("user") is not None:
        return redirect(url_for("main.dashboard"))
    return render_template("landing.html")


@bp.get("/dashboard")
@login_required
def dashboard():
    db = get_db()
    quotes = db.execute(
        """
        SELECT q.*, (SELECT COUNT(*) FROM quote_items qi WHERE qi.quote_id = q.id) AS items_count
        FROM quotes q
        WHERE q.user_id = ?
        ORDER BY q.created_at DESC, q.id DESC
        """,
        (g.user["id"],),
    ).fetchall()
    stats = db.execute(
        """
        SELECT
            COUNT(*) AS total_quotes,
            COALESCE(SUM(CASE WHEN status = 'signed' THEN 1 ELSE 0 END), 0) AS signed_quotes,
            COALESCE(SUM(total_agorot), 0) AS total_value,
            COALESCE(SUM(CASE WHEN status = 'signed' THEN total_agorot ELSE 0 END), 0) AS signed_value
        FROM quotes
        WHERE user_id = ?
        """,
        (g.user["id"],),
    ).fetchone()
    return render_template("dashboard.html", quotes=quotes, stats=stats)


@bp.get("/healthz")
def healthz():
    try:
        get_db().execute("SELECT 1").fetchone()
    except Exception:
        return jsonify(status="error", database="unavailable"), 503
    return jsonify(status="ok", service="quoteclick"), 200


LEGAL_PAGES = {
    "terms": {
        "title": "תנאי שימוש",
        "subtitle": "Terms of Service · QuoteClick (הצעה בקליק)",
        "sections": [
            ("מפעיל השירות", "QuoteClick is operated by Amitay David (Israel). Contact: amitydavid7@gmail.com"),
            ("מהות השירות", "״הצעה בקליק״ היא תוכנה (SaaS) ליצירה, שליחה וחתימה של הצעות מחיר. השירות אינו ייעוץ משפטי, חשבונאי או מס."),
            ("תמחור", "מסלול חינמי: 2 הצעות מחיר. מסלול Pro: הצעות ללא הגבלה ב-49 ₪ או $14 לחודש. Free plan: 2 quotes. Pro plan: $14/month or 49 ILS/month. המנוי מתחדש מדי חודש עד לביטול."),
            ("ביטול", "אפשר לבטל בכל עת דרך הקישור בקבלה מ-Paddle, ב-paddle.net או בפנייה אלינו. הגישה נשמרת עד סוף התקופה ששולמה."),
            ("Merchant of Record", "Our order process is conducted by our online reseller Paddle.com. Paddle.com is the Merchant of Record for all our orders. Paddle provides all customer service inquiries and handles returns."),
            ("חשבון משתמש", "המשתמש אחראי לשמירת פרטי ההתחברות ולכל פעילות בחשבונו."),
            ("אחריות לתוכן", "המשתמש אחראי לתוכן ההצעות, למחירים, לתנאים ולעמידה בדין. הניסוחים האוטומטיים הם נוסח בסיס בלבד."),
            ("שימוש מותר וזמינות", "אין להעלות תוכן בלתי חוקי, מטעה או מפר זכויות. חשבון מפר עלול להיות מושעה. איננו מתחייבים לזמינות ללא הפרעות."),
        ],
    },
    "privacy": {
        "title": "מדיניות פרטיות",
        "subtitle": "Privacy Policy · QuoteClick",
        "sections": [
            ("מפעיל", "Amitay David (Israel). Contact: amitydavid7@gmail.com"),
            ("איזה מידע נשמר", "אימייל, שם, סיסמה מגובבת, פרטי העסק והלקוח, פריטים, מחירים, תנאים וחתימות."),
            ("למה משמש המידע", "להפעלת החשבון, הפקת ההצעות, שליחה ללקוחות, ניהול המנוי ותמיכה. איננו מוכרים מידע אישי."),
            ("תשלומים", "Payments are processed by Paddle.com (Merchant of Record) under Paddle's privacy policy. We do not store card details."),
            ("עוגיות", "עוגיית הפעלה חיונית בלבד. בעמוד התשלום נטען קוד של Paddle."),
            ("שמירה ומחיקה", "המידע נשמר כל עוד החשבון פעיל. למחיקת חשבון או קבלת עותק פנו אלינו בדוא״ל."),
        ],
    },
    "refund": {
        "title": "מדיניות החזרים",
        "subtitle": "Refund Policy · QuoteClick Pro",
        "sections": [
            ("14 ימים", "ניתן לקבל החזר מלא בתוך 14 יום ממועד החיוב. We offer a full refund within 14 days of purchase."),
            ("איך מבקשים", "Refunds are processed by Paddle.com, our Merchant of Record. Request via paddle.net or amitydavid7@gmail.com."),
            ("ביטול מנוי", "אפשר לבטל בכל עת. You may cancel your subscription at any time."),
        ],
    },
}


@bp.get("/terms")
def terms():
    return render_template("legal.html", page=LEGAL_PAGES["terms"])


@bp.get("/privacy")
def privacy():
    return render_template("legal.html", page=LEGAL_PAGES["privacy"])


@bp.get("/refund")
def refund():
    return render_template("legal.html", page=LEGAL_PAGES["refund"])


@bp.get("/welcome")
def welcome():
    return redirect(url_for("main.landing"))
