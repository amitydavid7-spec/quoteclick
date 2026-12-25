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
        "subtitle": "הכללים לשימוש בשירות ״הצעה בקליק״.",
        "sections": [
            ("מהות השירות", "״הצעה בקליק״ היא פלטפורמה ליצירה, עריכה, שליחה וחתימה של הצעות מחיר. השירות מסופק ככלי תוכנה (SaaS) ואינו מהווה ייעוץ משפטי, חשבונאי או מס."),
            ("חשבון משתמש", "המשתמש אחראי לשמירת סודיות פרטי ההתחברות שלו ולכל פעילות שתבוצע בחשבונו. יש למסור פרטים מדויקים ולהשתמש בשירות בהתאם לדין."),
            ("מכסת החינם ומנוי Pro", "כל משתמש חדש מקבל שתי הצעות מחיר חינם. מעבר לכך נדרש מנוי Pro בעלות של 49 ₪ לחודש, או קוד קופון תקף. תנאי החיוב והביטול ייקבעו בהתאם לאמצעי התשלום החיצוני שבו נעשה השימוש."),
            ("אחריות לתוכן ההצעה", "המשתמש אחראי לתוכן ההצעות, למחירים, לתנאי התשלום, לתנאי האחריות ולעמידה בהוראות הדין. הניסוחים המוצעים על ידי המערכת הם נוסח בסיס בלבד ויש להתאימם לנסיבות העניין."),
            ("שימוש מותר", "אין להשתמש בשירות להעלאת תוכן בלתי חוקי, פוגעני, מטעה או המפר זכויות קניין רוחני של אחרים. אנו רשאים להשעות חשבון המפר תנאים אלה."),
            ("זמינות ושינויים", "אנו שואפים לזמינות רציפה של השירות, אך איננו מתחייבים לפעילות ללא הפרעות. השירות עשוי להתעדכן מעת לעת, ותנאים אלה עשויים להשתנות בהתאם לשינויים בשירות."),
        ],
    },
    "privacy": {
        "title": "מדיניות פרטיות",
        "subtitle": "איך אנחנו שומרים על המידע שלכם.",
        "sections": [
            ("איזה מידע נשמר", "בעת ההרשמה נשמרים כתובת הדוא״ל, שם מלא (אם הוזן) וסיסמה מוצפנת. בעת יצירת הצעות נשמרים פרטי העסק, פרטי הלקוח, הפריטים, המחירים, תנאי ההצעה והחתימה הדיגיטלית שהעליתם."),
            ("למה משמש המידע", "המידע משמש להפעלת החשבון, יצירת ההצעות, שמירת ההיסטוריה, שליחת קישורים ללקוחות, ניהול מכסת החינם ומנוי Pro, ותמיכה טכנית."),
            ("אבטחת מידע", "סיסמאות אינן נשמרות כטקסט גלוי אלא כגיבוב חד-כיווני. התקשורת עם השרת מוצפנת כאשר השירות פועל תחת HTTPS, והקישורים להצעות משתמשים באסימונים אקראיים שאינם ניתנים לניחוש."),
            ("שיתוף עם צדדים שלישיים", "ההצעה נשלחת לוואטסאפ רק כאשר אתם לוחצים על כפתור השליחה, ובאחריותכם לוודא שהנמען הוא הלקוח המיועד. איננו מוכרים מידע אישי לצדדים שלישיים."),
            ("שמירה ומחיקה", "המידע נשמר כל עוד החשבון פעיל. ניתן למחוק הצעות דרך לוח הבקרה; למחיקת חשבון ומידע אישי ניתן לפנות אלינו בכתובת הדוא״ל של השירות."),
            ("עוגיות", "השירות משתמש בעוגיית הפעלה חיונית בלבד לשמירת סשן ההתחברות ואבטחת הטפסים. אין שימוש בעוגיות פרסום או מעקב."),
        ],
    },
}

@bp.get("/terms")
def terms():
    return render_template("legal.html", page=LEGAL_PAGES["terms"])


@bp.get("/privacy")
def privacy():
    return render_template("legal.html", page=LEGAL_PAGES["privacy"])
