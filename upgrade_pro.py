#!/usr/bin/env python3
"""
upgrade_pro.py - שדרוג QuoteClick (הצעה בקליק)
================================================================================
הרצה (מתיקיית הפרויקט, איפה ש-app.py נמצא):
    python upgrade_pro.py
    python -m unittest discover -s tests
    git diff        # ואז commit + push
גיבוי של כל קובץ שהשתנה נשמר ב- .upgrade_backup/ . הרצה חוזרת בטוחה.
אם דפוס צפוי לא נמצא, הסקריפט עוצר ולא משנה כלום.

סיכום השינויים
--------------
עיצוב:
  - ערכת צבעים כהה (כחול-לילה וזהב) לכל המסכים: static/css/pro-theme.css,
    נוצרת מתוך styles.css הקיים. מסמך ההצעה, ההדפסה וה-PDF נשארים לבנים.
  - שדות קלט ב-16px (בלי זום באייפון), פוקוס מודגש, ריווח למובייל, RTL.
  - מסך upgrade נכתב מחדש. דף הנחיתה נשמר, בצבעים ובפונט של האפליקציה.
אבטחה:
  - הוסר /api/paddle-upgrade (שדרוג בלי אימות תשלום).
  - חתימת לקוח לא נדרסת ב-API (409, עדכון אטומי). כפתור "החלפת החתימה" הוסר.
    עריכת הצעה על ידי בעל העסק עדיין מאפסת חתימה, עם הודעה (התנהגות קיימת).
  - Rate limit: הרשמה 10 לשעה ל-IP (ו-100 לשעה בסך הכול), התחברות 50 ל-IP
    ו-30 לאימייל ב-15 דקות, בנוסף לחסימת הכישלונות הקיימת.
  - Cookie מאובטח ו-HSTS אוטומטית ב-Render.
תשלומים ומשפטי:
  - /paddle/webhook מאומת (HMAC, חלון 5 דקות), Paddle Checkout במסך השדרוג.
  - /terms /privacy /refund מוגשים פעם אחת, בעברית עם סעיפי אנגלית ל-Paddle.
    /welcome מפנה לדף הנחיתה.

הגדרת Paddle (קודם Sandbox, אחר כך Live)
----------------------------------------
1. Catalog > Products: מוצר "QuoteClick Pro", מחיר חודשי 14 USD, ועם
   price override לישראל של 49 ILS. העתק את ה-Price ID (pri_...).
2. Developer tools > Authentication: צור Client-side token
   (test_... ב-Sandbox, live_... ב-Live).
3. Developer tools > Notifications: יעד Webhook בכתובת
       https://<הדומיין>/paddle/webhook
   אירועים: כל subscription.* . העתק את ה-Secret key (pdl_ntfset_...).
4. Checkout > Checkout settings > Default payment link:
       https://<הדומיין>/upgrade
5. Website approval: הגש את הדומיין. ודא שהשם Amitay David בדף זהה לשם בחשבון.
6. משתני סביבה ב-Render:
       PADDLE_CLIENT_TOKEN=...
       PADDLE_PRICE_ID=pri_...        (אפשר כמה, מופרדים בפסיק)
       PADDLE_WEBHOOK_SECRET=pdl_ntfset_...
       SECRET_KEY=<מחרוזת אקראית ארוכה וקבועה>
   Sandbox מזוהה אוטומטית לפי token שמתחיל ב-test_.
7. בדיקה: רכישה בכרטיס בדיקה של Sandbox, וודא שהחשבון הפך ל-Pro.
   ביטול מנוי ב-Paddle צריך להחזיר למסלול חינמי.

חובה לדעת
---------
- SQLite על Render חינמי נמחק בכל deploy או restart, כולל מנויים. לפני גבייה
  אמיתית: דיסק קבוע (תוכנית בתשלום) עם DATABASE_PATH=/var/data/quoteclick.db,
  או מסד נתונים חיצוני.
- החזר כספי לא שולל Pro לבד: אחרי refund בטל גם את המנוי ב-Paddle.
- ה-Rate limit בזיכרון של תהליך אחד (מתאים ל-workers=1) ומתאפס ב-restart.
  חסימה לפי אימייל מאפשרת לתוקף לנעול חשבון ל-15 דקות.
- ב-Render ה-IP נלקח מ-CF-Connecting-IP (לא מתועד רשמית על ידי Render).
  מחוץ ל-Render מאחורי proxy הגדר TRUSTED_PROXY_HOPS=1.
- המסמכים המשפטיים הם טיוטה, לא ייעוץ משפטי.
- לא נבדק מול Paddle אמיתית.
================================================================================
"""
import colorsys
import pathlib
import py_compile
import re
import shutil
import sys

ROOT = pathlib.Path.cwd()
BACKUP = ROOT / ".upgrade_backup"
STAGED: dict[str, str] = {}


def die(msg):
    sys.exit("ABORT (לא שונה דבר): " + msg)


def read(rel):
    if rel in STAGED:
        return STAGED[rel]
    path = ROOT / rel
    if not path.is_file():
        die(f"חסר הקובץ {rel}. הרץ מתיקיית הפרויקט.")
    return path.read_text(encoding="utf-8")


def patch(rel, old, new, done):
    text = read(rel)
    if done in text:
        return
    if old not in text:
        die(f"לא נמצא בקובץ {rel}: {old[:70]!r}")
    STAGED[rel] = text.replace(old, new, 1)


# ============================================================================
# Embedded files
# ============================================================================
PADDLE_PY = r'''"""Verified Paddle Billing webhook and checkout settings."""
import hashlib
import hmac
import json
import os
import time
from datetime import timedelta

from flask import Blueprint, request

from db import get_db
from helpers import now_iso, parse_iso

bp = Blueprint("paddle", __name__)

CHECKOUT_CSP = (
    "default-src 'self'; script-src 'self' https://cdn.paddle.com; "
    "style-src 'self' 'unsafe-inline' https://cdn.paddle.com; img-src 'self' data: https:; "
    "font-src 'self' data:; connect-src 'self' https://*.paddle.com; "
    "frame-src https://*.paddle.com; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
)


def price_ids():
    return [p.strip() for p in os.getenv("PADDLE_PRICE_ID", "").split(",") if p.strip()]


def checkout_config():
    token = os.getenv("PADDLE_CLIENT_TOKEN", "").strip()
    prices = price_ids()
    return {"token": token, "price": prices[0]} if token and prices else None


def _valid(raw, header, secret):
    parts = [p.split("=", 1) for p in header.split(";") if "=" in p]
    ts = next((v for k, v in parts if k == "ts"), "")
    if not secret or not ts.isdigit() or abs(time.time() - int(ts)) > 300:
        return False
    mac = hmac.new(secret.encode(), ts.encode() + b":" + raw, hashlib.sha256).hexdigest()
    return any(k == "h1" and hmac.compare_digest(v.encode(), mac.encode()) for k, v in parts)


def _time(value):
    return parse_iso(value.replace("Z", "+00:00")) if isinstance(value, str) else None


@bp.post("/paddle/webhook")
def webhook():
    raw = request.get_data()
    secret = os.getenv("PADDLE_WEBHOOK_SECRET", "").strip()
    if not _valid(raw, request.headers.get("Paddle-Signature", ""), secret):
        return {"error": "bad signature"}, 401
    try:
        event = json.loads(raw)
        kind, data = event["event_type"], event["data"]
        sub_id, occurred = str(data["id"]), _time(event["occurred_at"])
    except (ValueError, KeyError, TypeError):
        return {"error": "bad payload"}, 400
    if not kind.startswith("subscription.") or occurred is None:
        return {"ok": True}

    db = get_db()
    db.execute("CREATE TABLE IF NOT EXISTS paddle_subscriptions ("
               "id TEXT PRIMARY KEY, user_id INTEGER NOT NULL, granted_until TEXT, occurred_at TEXT NOT NULL)")
    db.commit()
    db.execute("BEGIN IMMEDIATE")
    try:
        _apply(db, sub_id, occurred, data)
        db.commit()
    except Exception:
        db.rollback()
        raise  # 500 makes Paddle retry
    return {"ok": True}


def _apply(db, sub_id, occurred, data):
    row = db.execute("SELECT * FROM paddle_subscriptions WHERE id = ?", (sub_id,)).fetchone()
    if row and _time(row["occurred_at"]) > occurred:
        return  # older event delivered late
    status = data.get("status")
    paid_price = any((i.get("price") or {}).get("id") in price_ids() for i in data.get("items") or [])
    uid = str(row["user_id"]) if row else str((data.get("custom_data") or {}).get("user_id", ""))
    if not uid.isdigit() or (row is None and not paid_price):
        return
    user = db.execute("SELECT plan, pro_until FROM users WHERE id = ?", (int(uid),)).fetchone()
    if user is None:
        return
    lifetime = user["plan"] == "pro" and not user["pro_until"]
    granted = row["granted_until"] if row else None
    ends = _time((data.get("current_billing_period") or {}).get("ends_at"))

    if status in ("active", "trialing") and paid_price and ends:
        target = ends + timedelta(days=3)  # renewal grace
        if not lifetime:
            current = parse_iso(user["pro_until"]) if user["plan"] == "pro" else None
            db.execute("UPDATE users SET plan = 'pro', pro_until = ? WHERE id = ?",
                       (max(target, current or target).isoformat(timespec="seconds"), int(uid)))
        granted = target.isoformat(timespec="seconds")
    elif status in ("canceled", "paused"):
        # Revoke only time that Paddle granted; coupon time stacked on top is kept.
        if granted and user["pro_until"] == granted:
            db.execute("UPDATE users SET pro_until = ? WHERE id = ?", (now_iso(), int(uid)))

    db.execute("INSERT OR REPLACE INTO paddle_subscriptions VALUES (?, ?, ?, ?)",
               (sub_id, int(uid), granted, occurred.isoformat()))
'''

RATE_LIMIT_PY = r'''

# ---------- Rate limiting (in memory, single process) ----------
_RATE_LOCK = threading.Lock()


def client_ip() -> str:
    chain = [p.strip() for p in request.headers.get("X-Forwarded-For", "").split(",") if p.strip()]
    if os.getenv("RENDER"):
        cf = request.headers.get("CF-Connecting-IP", "").strip()
        if cf or chain:
            return cf or chain[0]
    hops = int(os.getenv("TRUSTED_PROXY_HOPS", "0") or 0)
    if hops and len(chain) >= hops:
        return chain[-hops]
    return request.remote_addr or "unknown"


def rate_limited(bucket: str, key: str, limit: int, window: int) -> bool:
    """Record an attempt and return True when the limit is already used up."""
    now = time.time()
    with _RATE_LOCK:
        store = current_app.extensions.setdefault("rate_limit", {})
        if len(store) > 10000:
            for k in [k for k, v in store.items() if not v or now - v[-1] > 3600]:
                del store[k]
        hits = [t for t in store.get((bucket, key), []) if now - t < window]
        blocked = len(hits) >= limit
        if not blocked:
            hits.append(now)
        store[(bucket, key)] = hits
    return blocked
'''

CHECKOUT_JS = r'''(function () {
  var btn = document.getElementById('paddleBtn');
  if (!btn) return;
  var d = btn.dataset;
  if (!window.Paddle) {
    btn.textContent = 'התשלום לא נטען. רעננו את הדף';
    return;
  }
  if (d.token.indexOf('test_') === 0) window.Paddle.Environment.set('sandbox');
  window.Paddle.Initialize({ token: d.token });
  btn.disabled = false;
  btn.addEventListener('click', function () {
    window.Paddle.Checkout.open({
      items: [{ priceId: d.price, quantity: 1 }],
      customer: { email: d.email },
      customData: { user_id: d.uid },
      settings: { displayMode: 'overlay', theme: 'dark', successUrl: window.location.origin + '/upgrade?paid=1' }
    });
  });
})();
'''

UPGRADE_HTML = r'''{% extends "layouts/app.html" %}
{% from "partials/icons.html" import icon %}

{% block title %}{{ 'המנוי שלי' if user_is_pro else 'שדרוג ל-Pro' }}{% endblock %}
{% block page_id %}upgrade{% endblock %}

{% block app_content %}
<div class="up">
  <header class="up-head">
    <h1>{{ 'המנוי שלי' if user_is_pro else 'שדרוג ל-Pro' }}</h1>
    <a class="btn btn-outline btn-sm" href="{{ url_for('main.dashboard') }}">{{ icon('arrow-right', 16) }} לוח הבקרה</a>
  </header>

  {% if request.args.get('paid') == '1' and not user_is_pro %}
    <p class="up-note" role="status">התשלום התקבל. המנוי נפתח בדרך כלל תוך דקה, רעננו את הדף.</p>
  {% endif %}
  {% if reason == 'limit' and not user_is_pro %}
    <p class="up-note" role="status"><strong>הגעתם למכסת 2 ההצעות החינמיות.</strong> ההצעות שיצרתם נשמרות. שדרגו כדי ליצור הצעות חדשות.</p>
  {% endif %}

  {% if user_is_pro %}
    <section class="up-plan">
      <h2>מנוי Pro פעיל</h2>
      <p>{% if pro_until_display %}בתוקף עד <strong>{{ pro_until_display }}</strong>.{% else %}ללא הגבלת זמן.{% endif %} אפשר ליצור הצעות ללא הגבלה.</p>
      <a class="btn btn-gold btn-lg btn-block" href="{{ url_for('quotes.new_quote') }}">{{ icon('plus', 18) }} הצעה חדשה</a>
      <p class="up-small">לניהול או ביטול מנוי בתשלום: הקישור בקבלה מ-Paddle, או <a href="https://paddle.net" rel="noopener" target="_blank">paddle.net</a>.</p>
    </section>
  {% else %}
    <section class="up-plan">
      <h2>Pro</h2>
      <p class="up-price"><strong>₪{{ pro_price }}</strong><span>לחודש · <bdi dir="ltr">$14/mo</bdi></span></p>
      <ul>
        <li>{{ icon('check', 18) }} הצעות מחיר ללא הגבלה</li>
        <li>{{ icon('check', 18) }} PDF, שליחה בוואטסאפ וקישור ללקוח</li>
        <li>{{ icon('check', 18) }} חתימה דיגיטלית מהטלפון של הלקוח</li>
        <li>{{ icon('check', 18) }} ביטול בכל עת</li>
      </ul>
      {% if paddle %}
        <button type="button" id="paddleBtn" class="btn btn-gold btn-lg btn-block" disabled data-token="{{ paddle.token }}" data-price="{{ paddle.price }}" data-email="{{ current_user.email }}" data-uid="{{ current_user.id }}">שדרוג ל-Pro</button>
      {% elif payment_url %}
        <a class="btn btn-gold btn-lg btn-block" href="{{ payment_url }}" target="_blank" rel="noopener noreferrer">מעבר לתשלום מאובטח</a>
      {% else %}
        <button type="button" class="btn btn-gold btn-lg btn-block" disabled>התשלום עדיין לא זמין</button>
      {% endif %}
      <p class="up-small">התשלום מעובד על ידי Paddle.com. בלחיצה אתם מאשרים את <a href="{{ url_for('main.terms') }}">תנאי השימוש</a> ואת <a href="{{ url_for('main.refund') }}">מדיניות ההחזרים</a>.</p>
    </section>
  {% endif %}

  <section class="up-coupon" id="coupon">
    <h2>יש לכם קוד קופון?</h2>
    <form method="post" action="{{ url_for('billing.redeem') }}">
      <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
      <label class="sr-only" for="couponCode">קוד קופון</label>
      <input type="text" id="couponCode" name="code" placeholder="PRO-XXXX-XXXX" dir="ltr" autocomplete="off" autocapitalize="characters" spellcheck="false" maxlength="40" required>
      <button type="submit" class="btn btn-outline">מימוש הקוד</button>
    </form>
  </section>
</div>
{% endblock %}

{% block scripts %}
{% if paddle and not user_is_pro %}
<script src="https://cdn.paddle.com/paddle/v2/paddle.js"></script>
<script src="{{ url_for('static', filename='js/paddle-checkout.js') }}"></script>
{% endif %}
{% endblock %}
'''

LEGAL_PY = r'''LEGAL_PAGES = {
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
'''

THEME_EXTRA = r'''
/* ---------- hand-tuned layer ---------- */
input, select, textarea { font-size: 16px !important; }
@media screen {
  :root { color-scheme: dark; }
  body, body.app-body, body.auth-body, body.public-body, body.legal-body, body.error-body { background: #0a101d; color: #eef2fa; }
  a:focus-visible, button:focus-visible, input:focus-visible, select:focus-visible, textarea:focus-visible {
    outline: 2px solid #e3b45a; outline-offset: 2px; }
  .btn-dark { background: #26365a; color: #fff; }
  .btn-dark:hover { background: #30446f; color: #fff; }
  .btn-outline:hover { background: #1c2740; color: #fff; }
  .legal-aside-card .btn-gold, .btn-gold, .btn-gold:hover { color: #0e1b2e; }
  /* the quote itself stays a white sheet, as it prints */
  .doc { color: #0e1b2e; box-shadow: 0 24px 60px rgba(0,0,0,.45); }
  .doc h1, .doc h2, .doc h3, .doc h4 { color: #0e1b2e; }
  .auth-secure { display: block; text-align: center; }
  .auth-secure svg { display: inline-block; vertical-align: middle; }
}
.up { max-width: 520px; margin: 0 auto; display: flex; flex-direction: column; gap: 16px; }
.up-head { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; justify-content: space-between; }
.up h1 { font-size: 1.7rem; }
.up h2 { font-size: 1.25rem; }
.up-note { margin: 0; padding: 12px 14px; border-radius: 12px; background: #33280f; color: #f6dfa8; }
.up-plan { padding: 24px 20px; border-radius: 20px; background: #131c2e; border: 1px solid #e3b45a; display: flex; flex-direction: column; gap: 14px; }
.up-price { display: flex; flex-wrap: wrap; align-items: baseline; gap: 10px; margin: 0; }
.up-price strong { font: 700 3rem/1 var(--font-display); color: #e3b45a; }
.up-plan ul { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 10px; }
.up-plan li { display: flex; align-items: center; gap: 10px; }
.up-plan li svg { color: #e3b45a; flex: none; }
.up-small { margin: 0; font-size: .85rem; color: #93a1bb; }
.up a:not(.btn) { color: #f0cb7e; }
.up-coupon { padding: 18px 20px; border-radius: 16px; border: 1px solid #28344f; }
.up-coupon form { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 12px; }
.up-coupon input[type="text"] { flex: 1 1 200px; width: auto; min-width: 0; }
.up-coupon button { flex: 1 0 auto; }
'''

# ============================================================================
# Dark theme generator: re-emits every colour declaration in original order,
# so the cascade (hover, active, media queries) behaves exactly as before.
# ============================================================================
PAPER = re.compile(
    r"\.doc(?![\w-])|\.doc-|\.sign-(box|image|line|space|meta|placeholder|business)|\.clause|\.term-|"
    r"\.item-(title|desc)(?![\w-])|\.qty-pill|\.row-index|\.sig-pad|\.signed-mini|\.col-")
COLOR = re.compile(r"var\(--[\w-]+\)|#[0-9a-fA-F]{3,8}\b|rgba?\([^()]*\)|\bwhite\b")


def parse_color(token, variables):
    for _ in range(4):
        if token.startswith("var("):
            token = variables.get(token[4:-1], "")
    if token == "white":
        return (1.0, 1.0, 1.0, 1.0)
    if token.startswith("#"):
        h = token[1:]
        if len(h) in (3, 4):
            h = "".join(c * 2 for c in h)
        if len(h) not in (6, 8):
            return None
        vals = [int(h[i:i + 2], 16) / 255 for i in range(0, len(h), 2)]
        return tuple(vals) if len(vals) == 4 else (*vals, 1.0)
    if token.startswith("rgb"):
        nums = re.findall(r"[\d.]+", token)
        if len(nums) >= 3:
            return (*[float(n) / 255 for n in nums[:3]], float(nums[3]) if len(nums) > 3 else 1.0)
    return None


def map_color(kind, token, variables):
    c = parse_color(token, variables)
    if not c:
        return token
    r, g, b, a = c
    hue, light, _ = colorsys.rgb_to_hls(r, g, b)
    hue *= 360
    chroma = max(r, g, b) - min(r, g, b)
    semantic = chroma > .09 or (chroma > .035 and (90 < hue < 180 or hue < 15 or hue > 345))

    def hls(lightness, sat):
        rgb = colorsys.hls_to_rgb(hue / 360, lightness, sat)
        return "#" + "".join(f"{round(x * 255):02x}" for x in rgb)

    if kind == "bg":
        if light > .8:
            if a < .5:
                return token
            if semantic:
                return hls(.16, .4)
            dark = "#131c2e" if light >= .985 else "#0f1727" if light >= .945 else "#1c2740"
            if a < 1:
                return "rgba(%d,%d,%d,%s)" % (*[int(dark[i:i + 2], 16) for i in (1, 3, 5)], a)
            return dark
        if .6 < light and chroma < .09:
            return "#34415f"
    elif kind == "text":
        if light < .55 and a >= .5:
            navy = 200 < hue < 240
            if not navy and (chroma > .25 or (semantic and chroma > .15)):
                return hls(.70, .65)
            return "#eef2fa" if light < .2 else "#c3cde0" if light < .38 else "#93a1bb"
    elif kind == "border" and a >= .5:
        if light > .75:
            return hls(.30, .35) if semantic else "#28344f"
        if light < .3:
            return "#8fa6d6"
    return token


def css_blocks(css):
    i, n = 0, len(css)
    while i < n:
        start = css.find("{", i)
        if start < 0:
            return
        depth, j = 1, start + 1
        while j < n and depth:
            depth += {"{": 1, "}": -1}.get(css[j], 0)
            j += 1
        yield css[i:start].split(";")[-1].strip(), css[start + 1:j - 1]
        i = j


def convert(css, variables):
    out = []
    for selector, body in css_blocks(css):
        if selector.startswith("@media"):
            if "print" not in selector:
                inner = convert(body, variables)
                if inner:
                    out.append(f"{selector} {{\n{inner}\n}}")
            continue
        if selector.startswith("@") or selector == ":root":
            continue
        decls = []
        for decl in re.split(r";(?![^()]*\))", body):
            prop, sep, value = decl.partition(":")
            prop, value = prop.strip(), value.strip()
            if sep and (prop.startswith("background") or prop == "color"
                        or (prop.startswith("border") and "radius" not in prop)):
                decls.append((prop, value))
        if not decls:
            continue
        paper = bool(PAPER.search(selector))
        accent_bg = "btn-gold" in selector
        for prop, value in decls:
            if prop.startswith("background"):
                for token in COLOR.findall(value):
                    c = parse_color(token, variables)
                    if c and c[3] >= .5:
                        hue_l = colorsys.rgb_to_hls(*c[:3])[1]
                        if .45 < hue_l < .8 and max(c[:3]) - min(c[:3]) > .3:
                            accent_bg = True
        lines = []
        for prop, value in decls:
            kind = "bg" if prop.startswith("background") else "text" if prop == "color" else "border"
            if not paper and not (kind == "text" and accent_bg):
                value = COLOR.sub(lambda m: map_color(kind, m.group(0), variables), value)
            lines.append(f"  {prop}: {value};")
        out.append(selector + " {\n" + "\n".join(lines) + "\n}")
    return "\n".join(out)


def build_theme():
    css = re.sub(r"/\*.*?\*/", "", read("static/css/styles.css"), flags=re.S)
    variables = dict(re.findall(r"(--[\w-]+)\s*:\s*([^;}]+?)\s*;", css))
    return ("/* generated by upgrade_pro.py from styles.css */\n@media screen {\n"
            + convert(css, variables) + "\n}\n" + THEME_EXTRA)


# ============================================================================
# Patches
# ============================================================================
def stage():
    # app.py: drop the override routes appended after create_app()
    text = read("app.py")
    head, sep, rest = text.partition("\napp = create_app()\n")
    main_at = rest.find('if __name__ == "__main__":')
    if not sep or main_at < 0:
        die("מבנה app.py לא מוכר")
    STAGED["app.py"] = head + sep + "\n\n" + rest[main_at:]
    if "paddle_bp" not in STAGED["app.py"]:
        patch("app.py", "    app.register_blueprint(public_bp)\n",
              "    app.register_blueprint(public_bp)\n    from routes.paddle import bp as paddle_bp\n"
              "    app.register_blueprint(paddle_bp)\n", "paddle_bp")
    patch("app.py", 'os.getenv("SESSION_COOKIE_SECURE", "0") == "1"',
          'os.getenv("SESSION_COOKIE_SECURE", "1" if os.getenv("RENDER") else "0") == "1"',
          '"1" if os.getenv("RENDER")')
    patch("app.py", '        response.headers.setdefault("X-Content-Type-Options", "nosniff")\n',
          '        response.headers.setdefault("X-Content-Type-Options", "nosniff")\n'
          '        if os.getenv("RENDER"):\n'
          '            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")\n',
          "Strict-Transport-Security")

    # security.py
    patch("security.py", '"DELETE"}:\n        return None\n',
          '"DELETE"}:\n        return None\n    if request.path == "/paddle/webhook":  # HMAC verified\n'
          '        return None\n', "/paddle/webhook")
    if "def rate_limited" not in read("security.py"):
        patch("security.py", "import hmac\nimport secrets\n",
              "import hmac\nimport os\nimport secrets\nimport threading\nimport time\n", "import threading")
        STAGED["security.py"] = read("security.py").rstrip() + "\n" + RATE_LIMIT_PY

    # auth.py
    patch("routes/auth.py", "from security import rotate_csrf_token\n",
          "from security import client_ip, rate_limited, rotate_csrf_token\n", "client_ip, rate_limited")
    patch("routes/auth.py",
          '    ip = request.headers.get("X-Forwarded-For", request.remote_addr or "unknown").split(",")[0].strip()\n'
          '    return f"{ip}:{email.lower()}"\n',
          '    return f"{client_ip()}:{email.lower()}"\n', 'f"{client_ip()}:')
    patch("routes/auth.py",
          '        if len(form["full_name"]) > 0 and len(form["full_name"]) < 2:\n',
          '        if (rate_limited("register-ip", client_ip(), 10, 3600)\n'
          '                or rate_limited("register-all", "*", 100, 3600)):\n'
          '            return render_template("auth/register.html", form=form, next=request.args.get("next", ""),\n'
          '                                   error="יותר מדי ניסיונות הרשמה. נסו שוב בעוד שעה."), 429\n'
          '        if len(form["full_name"]) > 0 and len(form["full_name"]) < 2:\n',
          '"register-ip"')
    patch("routes/auth.py",
          "        if _too_many_failures(key):\n",
          '        if (_too_many_failures(key) or rate_limited("login-ip", client_ip(), 50, 900)\n'
          '                or rate_limited("login-email", email, 30, 900)):\n',
          '"login-ip"')

    # quotes.py: client signature cannot be overwritten
    patch("routes/quotes.py",
          '    signature, error = validate_signature_data(data.get("signature"))\n',
          '    if quote_row["signature_data"]:\n        return jsonify(error="ההצעה כבר נחתמה."), 409\n'
          '    signature, error = validate_signature_data(data.get("signature"))\n',
          'if quote_row["signature_data"]:\n        return jsonify')
    patch("routes/quotes.py",
          "    db.execute(\n        \"\"\"\n        UPDATE quotes\n        SET signature_data = ?, signed_at = ?, signed_by = ?, "
          "status = 'signed', updated_at = ?\n        WHERE id = ? AND user_id = ?\n",
          "    cur = db.execute(\n        \"\"\"\n        UPDATE quotes\n        SET signature_data = ?, signed_at = ?, signed_by = ?, "
          "status = 'signed', updated_at = ?\n        WHERE id = ? AND user_id = ? AND signature_data IS NULL\n",
          "AND user_id = ? AND signature_data IS NULL")
    patch("routes/quotes.py",
          '        (signature, now, signed_by, now, quote_id, g.user["id"]),\n    )\n    db.commit()\n',
          '        (signature, now, signed_by, now, quote_id, g.user["id"]),\n    )\n    db.commit()\n'
          '    if cur.rowcount == 0:\n        return jsonify(error="ההצעה כבר נחתמה."), 409\n',
          'if cur.rowcount == 0:\n        return jsonify(error="ההצעה כבר נחתמה.")')
    view = read("templates/quote_view.html")
    STAGED["templates/quote_view.html"] = re.sub(
        r"\n\s*<button[^\n]*data-open-signature>החלפת החתימה</button>", "", view)

    # billing.py
    patch("routes/billing.py",
          "from flask import Blueprint, current_app, flash, g, redirect, render_template, request, url_for\n",
          "from flask import Blueprint, current_app, flash, g, make_response, redirect, render_template, request, url_for\n",
          "make_response")
    patch("routes/billing.py", "from security import login_required\n",
          "from routes.paddle import CHECKOUT_CSP, checkout_config\nfrom security import login_required\n",
          "CHECKOUT_CSP, checkout_config")
    patch("routes/billing.py", '    return render_template("upgrade.html", reason=reason)\n',
          '    paddle = checkout_config()\n'
          '    response = make_response(render_template("upgrade.html", reason=reason, paddle=paddle))\n'
          '    if paddle:\n        response.headers["Content-Security-Policy"] = CHECKOUT_CSP\n'
          '    return response\n', "paddle=paddle")

    # main.py: single source for legal pages
    head, sep, _ = read("routes/main.py").partition("LEGAL_PAGES = {")
    if not sep:
        die("LEGAL_PAGES לא נמצא ב-routes/main.py")
    STAGED["routes/main.py"] = head + LEGAL_PY

    # new files
    STAGED["routes/paddle.py"] = PADDLE_PY
    STAGED["static/js/paddle-checkout.js"] = CHECKOUT_JS
    STAGED["templates/upgrade.html"] = UPGRADE_HTML
    STAGED["static/css/pro-theme.css"] = build_theme()

    # templates
    patch("templates/base.html", "  {% block extra_head %}{% endblock %}\n",
          "  <link rel=\"stylesheet\" href=\"{{ url_for('static', filename='css/pro-theme.css') }}\">\n"
          "  {% block extra_head %}{% endblock %}\n", "pro-theme.css")
    for rel in ("templates/legal.html", "templates/layouts/auth.html"):
        page = read(rel)
        if "main.refund" not in page:
            link = "<a href=\"{{ url_for('main.privacy') }}\">מדיניות פרטיות</a>"
            sep = " · " if "auth" in rel else "\n      "
            if link not in page:
                die(f"קישור הפרטיות לא נמצא ב-{rel}")
            STAGED[rel] = page.replace(
                link, link + sep + "<a href=\"{{ url_for('main.refund') }}\">מדיניות החזרים</a>")

    # landing: same page and pricing, app palette and font
    land = read("templates/landing.html")
    for old, new in (
        ('<link href="https://googleapis.com" rel="stylesheet">',
         '<meta name="csrf-token" content="{{ csrf_token() }}">\n<link rel="stylesheet" href="/static/fonts/fonts.css">'),
        ("linear-gradient(135deg, #2563eb, #38bdf8); color: #fff", "linear-gradient(135deg, #c8973d, #f0cb7e); color: #0e1b2e"),
        ("background:#2563eb;color:#fff", "background:#e3b45a;color:#0e1b2e"),
        ("#38bdf8", "#e3b45a"), ("#818cf8", "#f3d9a0"),
        ("rgba(56, 189, 248", "rgba(227, 180, 90"), ("rgba(56,189,248", "rgba(227,180,90"),
        ("rgba(37, 99, 235", "rgba(200, 151, 61"),
        ("font-size:15px;margin-bottom:10px", "font-size:16px;margin-bottom:10px"),
        ("49 ₪ <span", "₪49 <span"),
        ('<div class="grid">', '<div class="grid" id="features">'),
        (".logo { font-size: 22px;", ".logo { font-size: 18px;"),
        (".nav-btn { background", ".nav-btn { white-space: nowrap; background"),
    ):
        land = land.replace(old, new)
    if 'id="how"' not in land:
        land = land.replace('<input id="demoInput"', '<span id="how"></span>\n    <input id="demoInput"')
    STAGED["templates/landing.html"] = land


def commit():
    originals = {}
    for rel, text in STAGED.items():
        path = ROOT / rel
        originals[rel] = path.read_bytes() if path.exists() else None
        if originals[rel] is not None and not (BACKUP / rel).exists():
            (BACKUP / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, BACKUP / rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    try:
        for rel in STAGED:
            if rel.endswith(".py"):
                py_compile.compile(str(ROOT / rel), doraise=True)
    except py_compile.PyCompileError as exc:
        for rel, data in originals.items():
            (ROOT / rel).unlink() if data is None else (ROOT / rel).write_bytes(data)
        die(f"שגיאת תחביר, הקבצים שוחזרו: {exc}")


if __name__ == "__main__":
    if not (ROOT / "app.py").is_file():
        die("app.py לא נמצא. הרץ מתיקיית הפרויקט.")
    stage()
    commit()
    print(f"בוצע: {len(STAGED)} קבצים. גיבוי ב-.upgrade_backup/")
    print("הוראות Paddle בראש הקובץ upgrade_pro.py")
