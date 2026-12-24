# הצעה בקליק · QuoteClick

מיקרו-SaaS בעברית (RTL) להפקת הצעות מחיר מקצועיות: טופס חכם, ניסוח תנאי תשלום ואחריות, חישוב מע״מ 18% אוטומטי, תצוגה מעוצבת, חתימה דיגיטלית על המסך, הורדת PDF/הדפסה ושליחה בוואטסאפ עם קישור ציבורי לחתימת הלקוח.

- **Backend:** Flask 3.1 + SQLite (ללא ORM), `gunicorn` לפרודקשן.
- **Frontend:** Jinja2 + CSS/JS ונילים (ללא CDN, ללא JS מוטמע — CSP `script-src 'self'`).
- **פונטים:** Frank Ruhl Libre + Heebo (מאוחסנים מקומית ב-`static/fonts`).
- **מסלולים:** 2 הצעות חינם לכל משתמש חדש, ואז Pro ב-₪49/חודש (קישור תשלום חיצוני + מימוש קוד קופון).

---

## הרצה מקומית מהירה

דרישות: Python 3.11+ (נבדק על 3.14).

```bash
cd ~/quoteclick
pip install -r requirements.txt
cp -n .env.example .env        # אם אין עדיין .env
python3 app.py
```

השרת עולה על `http://0.0.0.0:8000`:

- במחשב/טלפון באותה רשת Wi-Fi: `http://<כתובת-ה-IP-שלכם>:8000` (למשל `http://192.168.50.157:8000`)
- מקומית: `http://127.0.0.1:8000`
- בדיקת חיים: `GET /healthz` → `{"status": "ok"}`

לשינוי פורט: `PORT=8080 python3 app.py`.

### קוד קופון לדמו מקומי

```
QUOTE-PRO-2026
```

בסביבה המקומית `.env` מוגדר `SEED_DEMO_COUPON=1`, והקוד נוצר אוטומטית עם 30 ימי Pro ועד 1,000 מימושים. מפעילים אותו מהעמוד `/upgrade` (או מכל עמוד עם באנר השדרוג).

> **חשוב:** בפרודקשן הגדירו `SEED_DEMO_COUPON=0` וצרו קופונים ידנית עם ה-CLI (ראו בהמשך).

---

## משתני סביבה (`.env`)

| משתנה | ברירת מחדל | תיאור |
|---|---|---|
| `SECRET_KEY` | נוצר אוטומטית בקובץ `instance/secret.key` מקומית | מחרוזת אקראית ארוכה לחתימת עוגיות סשן. **חובה להגדיר בפרודקשן.** |
| `DATABASE_PATH` | `instance/quoteclick.db` | נתיב קובץ ה-SQLite (התיקייה נוצרת אוטומטית). ב-Render מוגדר `/tmp/quoteclick.db`; בפרודקשן עם דיסק קבוע — נתיב ה-mount (למשל `/var/data/quoteclick.db`). |
| `PAYMENT_URL` | ריק (הכפתור מושבת) | קישור התשלום החיצוני ל-Pro (Stripe Payment Link, PayBox, Grow, Meshulam, PayPal וכו׳). |
| `PUBLIC_BASE_URL` | ריק | הכתובת הציבורית של האפליקציה (למשל `https://quotes.example.co.il`), משמשת בקישורי השיתוף בוואטסאפ ובעמוד הציבורי. אם ריק — משתמש ב-`RENDER_EXTERNAL_URL` (ב-Render) ואם גם הוא ריק — נבנית מכתובת הבקשה. |
| `SESSION_COOKIE_SECURE` | `0` | הגדירו `1` כאשר האפליקציה מוגשת ב-HTTPS. |
| `SEED_DEMO_COUPON` | `0` | `1` = יצירת קוד הדמו `DEMO_COUPON_CODE` בהפעלה (רק לפיתוח/דמו). |
| `DEMO_COUPON_CODE` | `QUOTE-PRO-2026` | קוד הקופון היומי לדמו. |
| `DEMO_COUPON_DAYS` | `30` | מספר ימי Pro שיינתנו בקוד הדמו. |
| `VAT_RATE_BP` | `1800` | שיעור המע״מ ב-basis points (`1800` = 18%). |
| `PORT` | `8000` | הפורט של שרת הפיתוח (`python3 app.py`). |

### איך מחברים תשלום אמיתי?

האפליקציה אינה סולקת כרטיסי אשראי בעצמה. שני מסלולים:

1. **קישור תשלום (המומלץ):** צרו Payment Link ב-Stripe/PayBox/Grow/Meshulam/ PayPal בסך ₪49 לחודש, והגדירו אותו ב-`PAYMENT_URL`. כפתור "שדרוג ל-Pro ב-₪49" בעמוד `/upgrade` יוביל אליו.
2. **קופון לאחר תשלום:** אחרי שהתשלום נסלק, הנפיקו קוד קופון ללקוח (למשל עם `create-coupon --max-uses 1`), והלקוח מממש אותו בעמוד `/upgrade`. המימוש מאריך את תוקף ה-Pro בימי הקופון (ואם כבר יש Pro פעיל — מאריך מהתאריך הקיים).

---

## ניהול קופונים ב-CLI

```bash
# יצירת קוד אקראי ל-30 יום, 10 מימושים
flask --app app create-coupon --days 30 --max-uses 10

# יצירת קוד מותאם עם תוקף ופתק פנימי
flask --app app create-coupon --code CLIENT-2026 --days 30 --max-uses 1 --expires-days 14 --note "לקוח מסטודיו X"

# רשימת כל הקופונים והשימוש בהם
flask --app app list-coupons

# יצירת טבלאות (אידמפוטנטי; קורה גם אוטומטית בהפעלה)
flask --app app init-db
```

כללי קופון: הקוד אינו תלוי-רישיות, כל משתמש יכול לממש קוד פעם אחת, הקוד מוגבל ב-`max_uses`, ניתן להגדיר תאריך תפוגה, והמימוש מסומן בטרנזקציה (`BEGIN IMMEDIATE`) כדי למנוע כפילות.

---

## בדיקות ואיכות קוד

```bash
python3 -m compileall -q .
node --check static/js/app.js
node --check static/js/quote-form.js
node --check static/js/signature.js
node --check static/js/print.js
python3 -m unittest discover -s tests -v
```

חבילת הבדיקות (`tests/test_app.py`, 25 בדיקות) מכסה: דפים ציבוריים וכותרות אבטחה, הרשמה/התחברות/התנתקות, CSRF, יצירה ועריכה של הצעות, חישובי מע״מ (כולל עיגול), מצב טקסט חופשי (סיווג קטגוריה וחילוץ מחיר), מכסת 2 הצעות חינם ומעבר לעמוד השדרוג, מימוש קופונים (כולל תפוגה, `max_uses`, הוארכה), בידוד בין משתמשים, חתימות (בעלים וציבוריות, כולל 409 לחתימה כפולה), סימון "נשלח", הדפסה, CLI, ומוכנות לענן (Procfile, `gunicorn`, `render.yaml`, יצירת תיקיית DB מקוננת ו-`RENDER_EXTERNAL_URL`).

---

## מבנה הפרויקט

```
quoteclick/
├── app.py                 # Application factory, security headers, error handlers
├── db.py                  # SQLite connection, schema init, demo coupon, CLI commands
├── schema.sql             # users, quotes, quote_items, coupons, coupon_redemptions
├── money.py               # אגורות, מיסים, עיגול ROUND_HALF_UP, פורמט ₪
├── drafting.py            # ניסוח תנאי תשלום/אחריות, זיהוי קטגוריה, חילוץ מחיר מטקסט
├── helpers.py             # תאריכים בעברית, בדיקת תוקף Pro, מכסה
├── security.py            # CSRF, login_required, require_quote_creation_allowed
├── signatures.py          # אימות חתימת PNG כ-data URL
├── routes/
│   ├── main.py            # /, /dashboard, /healthz, /terms, /privacy
│   ├── auth.py            # /register, /login, /logout (הגבלת ניסיונות התחברות)
│   ├── quotes.py          # יצירה, צפייה, עריכה, מחיקה, הדפסה, APIs (draft/signature/sent)
│   ├── billing.py         # /upgrade, /billing/redeem
│   └── public.py          # /q/<token>, חתימת לקוח ציבורית
├── templates/             # base, layouts, partials, landing, auth, dashboard, quote_form, quote_view, print, public_quote, upgrade, legal, errors
├── static/
│   ├── css/styles.css     # מערכת עיצוב מלאה (ivory/ink/gold, RTL, רספונסיבי, הדפסה A4)
│   ├── js/                # app.js, quote-form.js, signature.js, print.js
│   ├── fonts/             # Frank Ruhl Libre + Heebo (woff2, מקומי)
│   └── favicon.svg
├── tests/test_app.py
├── requirements.txt       # Flask, gunicorn, python-dotenv, tzdata
├── Procfile               # web: gunicorn app:app
├── gunicorn.conf.py       # bind 0.0.0.0:$PORT, worker אחד + 4 threads (ידידותי ל-SQLite)
├── render.yaml            # Render Blueprint — Free Web Service
└── .env.example
```

---

## פריסה ב-Render.com (Free Web Service)

הפרויקט מוכן להעלאה ל-Render ברמת חינם:

- **`Procfile`** — `web: gunicorn app:app`
- **`requirements.txt`** — כולל `gunicorn==23.0.0`
- **`render.yaml`** — Blueprint שמגדיר את השירות: `runtime: python`, `plan: free`, `buildCommand: pip install -r requirements.txt`, `startCommand: gunicorn app:app`, `healthCheckPath: /healthz`, ומשתני סביבה.
- **`gunicorn.conf.py`** — מאזין ל-`0.0.0.0:$PORT` (ברירת מחדל `10000`, כמו Render) עם worker אחד ו-4 threads. ב-Render `GUNICORN_CMD_ARGS` קובע אוטומטית `--bind=0.0.0.0:10000`, ולכן `gunicorn app:app` עובד גם בלי דגלי `--bind`.

### אפשרות א׳ — Blueprint (הכי מהיר)

1. נכנסים ל-[Render Dashboard](https://dashboard.render.com) → **New → Blueprint**.
2. מחברים את חשבון ה-GitHub ובוחרים את המאגר `amitydavid7-spec/quoteclick` (ענף `main`).
3. Render קורא את `render.yaml` ומבקש ערך ל-`PAYMENT_URL` (קישור התשלום שלכם; אפשר להשאיר ריק ולהוסיף אחר כך). `SECRET_KEY` נוצר אוטומטית.
4. לוחצים **Apply** — בסיום הפריסה האפליקציה זמינה בכתובת `https://<service-name>.onrender.com` (למשל `https://quoteclick.onrender.com`).
5. **(אופציונלי) קופון Pro לדמו בענן:** ל-Free tier אין Shell ובסיס הנתונים מתאפס בכל הפעלה מחדש, ולכן קופון שנוצר ידנית לא ישרוד. כדי לבדוק את מסלול ה-Pro בענן, שנו ב-Render Dashboard (תחת Environment) את `SEED_DEMO_COUPON` ל-`1` — הקוד `QUOTE-PRO-2026` (30 ימי Pro) ייווצר אוטומטית בכל הפעלה. בפרודקשן אמיתי השאירו `SEED_DEMO_COUPON=0` והריצו `flask --app app create-coupon` דרך Render Shell או Job.

### אפשרות ב׳ — Web Service ידני

| שדה ב-Render | ערך |
|---|---|
| Language / Runtime | `Python 3` |
| Branch | `main` |
| Build Command | `pip install -r requirements.txt` |
| Start Command | `gunicorn app:app` |
| Instance Type | `Free` |
| Health Check Path | `/healthz` |

בחלק **Environment** הוסיפו:

| משתנה | ערך |
|---|---|
| `SECRET_KEY` | מחרוזת אקראית ארוכה (`python3 -c "import secrets; print(secrets.token_hex(32))"`) |
| `PAYMENT_URL` | קישור התשלום שלכם ל-Pro (או השאירו ריק — הכפתור יוצג כ"קישור התשלום טרם הוגדר") |
| `SESSION_COOKIE_SECURE` | `1` |
| `SEED_DEMO_COUPON` | `0` |
| `PUBLIC_BASE_URL` | אופציונלי — אם ריק, Render משתמש אוטומטית ב-`RENDER_EXTERNAL_URL` לקישורי השיתוף |
| `DATABASE_PATH` | `/tmp/quoteclick.db` (או השאירו ריק כדי להשתמש ב-`instance/quoteclick.db` שנוצרת אוטומטית) |

### חשוב לדעת על Free tier של Render

- **שינה בהמתנה (Spin down):** שירות Free נרדם אחרי 15 דקות ללא תנועה ומתעורר תוך כ-30–60 שניות בבקשה הבאה.
- **דיסק אפמרלי:** כל קובץ שנכתב בזמן ריצה — כולל קובץ ה-SQLite (`/tmp/quoteclick.db` או `instance/quoteclick.db`) — נמחק ב-restart, ב-redeploy או ב-spin-down. לכן Free tier מתאים לדמו/הדגמה; לנתונים קבועים צריך Render Postgres (דורש התאמת קוד) או תוכנית בתשלום עם Persistent Disk שבה מגדירים `DATABASE_PATH` לנתיב ה-mount (למשל `/var/data/quoteclick.db`).
- **מכסה:** 750 שעות-instance בחודש ל-Free web services.
- **פריסה מחדש:** כל push לענף `main` מפעיל אוטומטית build+deploy חדש.

### כללי גם ל-Railway / Fly.io / VPS

1. **Build:** `pip install -r requirements.txt`
2. **Start:** `gunicorn app:app` (או עם דגלים מפורשים: `gunicorn --workers 1 --threads 4 --timeout 60 --bind 0.0.0.0:$PORT app:app`).
3. **משתני סביבה:** `SECRET_KEY`, `PAYMENT_URL`, `PUBLIC_BASE_URL` (כתובת HTTPS ציבורית), `SESSION_COOKIE_SECURE=1`, `SEED_DEMO_COUPON=0`, ו-`DATABASE_PATH` על דיסק קבוע אם רוצים שהנתונים ישרדו.
4. **גיבוי:** `sqlite3 "$DATABASE_PATH" ".backup backup.db"` או העתקת הקובץ בזמן שקט.

---

## אבטחה — מה כבר מובנה

- סיסמאות עם `werkzeug.security` (hash + salt), מינימום 8 תווים.
- CSRF token על כל טפסי POST וכל בקשות ה-API (`X-CSRF-Token`), כולל הגנת SameSite=Lax ועוגיות HttpOnly.
- CSP קפדני: `script-src 'self'` (אין סקריפטים מוטמעים או חיצוניים), `img-src 'self' data:` (נדרש לחתימות ולחלק מהאייקונים), `frame-ancestors 'none'`.
- בידוד בעלות: כל הצעה נגישה רק לבעליה (404 למשתמש אחר); הקישור הציבורי `/q/<token>` הוא אקראי (`secrets`), לקריאה ולחתימת לקוח בלבד, עם `X-Robots-Tag: noindex, nofollow`.
- אימות חתימה: data URL של PNG בלבד (בדיקת magic bytes + אורך), עד ~1.1MB; גוף בקשה מוגבל ל-2MB.
- עריכת הצעה חתומה מאפסת חתימה וסטטוס ל-`draft` (כדי שלא תישאר חתימה על תוכן ששונה).
- הגבלת ניסיונות התחברות (rate limit בזיכרון) והגנת open-redirect בפרמטר `next`.
- הצעות שנוצרות נספרות במכסה (`users.quotes_used`) רק ביצירה מוצלחת; מחיקה או עריכה אינן מחזירות מכסה.

---

## שאלות נפוצות

**איך עובד החישוב?** כל הסכומים נשמרים באגורות (מספר שלם) כדי למנוע שגיאות נקודה צפה. מע״מ 18% מחושב לכל שורה (`ROUND_HALF_UP`) ומסוכם; המחיר שהוזן הוא לפני מע״מ.

**מה זה מצב "טקסט חופשי"?** כותבים משפט אחד (למשל "שיפוץ חדר אמבטיה ב-3,600 ₪" או "בניית אתר תדמית לעסק") והמערכת מזהה את התחום, מנסחת תנאי תשלום ואחריות מקצועיים בעברית, ומחלצת מחיר מהטקסט אם לא הוזן בנפרד.

**איך הלקוח חותם?** שולחים לו את הקישור הציבורי (או שולחים בוואטסאפ), הוא פותח בדפדפן, חותם עם האצבע/העכבר על המשטח, וההצעה מסומנת כנחתמה. אפשר גם להחתים אותו על המסך שלכם בעמוד ההצעה.

**איך מפיקים PDF?** בעמוד ההצעה או בעמוד הציבורי לוחצים "הדפסה / שמירה כ-PDF" — נפתח עמוד הדפסה נקי בגודל A4 עם חלון ההדפסה של הדפדפן (אפשר לבחור "שמור כ-PDF").

---

© הצעה בקליק · QuoteClick
