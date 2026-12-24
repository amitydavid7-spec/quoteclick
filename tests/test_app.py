"""End-to-end and unit tests for QuoteClick (הצעה בקליק).

Run from the project root:
    python3 -m unittest discover -s tests -v
"""
from __future__ import annotations

import base64
import os
import re
import struct
import tempfile
import unittest
import zlib
from decimal import Decimal
from unittest import mock

from app import create_app
from db import get_db
from drafting import extract_price_from_text, infer_category
from helpers import now_iso, parse_iso, utcnow
from money import calc_totals, format_money, parse_money_to_agorot, vat_label
from signatures import validate_signature_data

CSRF_META_RE = re.compile(r'<meta name="csrf-token" content="([^"]+)">')


def make_png_data_url() -> str:
    """Build a small valid RGBA PNG long enough to pass the 100-byte minimum."""

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    width, height = 120, 48
    rows = []
    for y in range(height):
        pixels = bytes(((x * 7 + y * 13) % 256) for x in range(width * 4))
        rows.append(b"\x00" + pixels)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"tEXt", b"Comment\x00quoteclick-test-signature")
        + chunk(b"IDAT", zlib.compress(b"".join(rows)))
        + chunk(b"IEND", b"")
    )
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


class MoneyAndDraftingUnitTests(unittest.TestCase):
    def test_parse_money_formats(self):
        self.assertEqual(parse_money_to_agorot("1,250.50"), 125050)
        self.assertEqual(parse_money_to_agorot("₪ 300"), 30000)
        self.assertEqual(parse_money_to_agorot("99.9"), 9990)
        self.assertEqual(parse_money_to_agorot(120), 12000)
        for bad in ("", "abc", "-5", None, "1.2.3"):
            with self.assertRaises(ValueError):
                parse_money_to_agorot(bad)

    def test_vat_rounds_half_up(self):
        totals = calc_totals([{"quantity": Decimal("1.5"), "unit_price_agorot": 9999}], 1800)
        self.assertEqual(totals["line_totals"], [14999])  # 149.985 -> 149.99
        self.assertEqual(totals["subtotal_agorot"], 14999)
        self.assertEqual(totals["vat_agorot"], 2700)  # 2699.82 -> 2700
        self.assertEqual(totals["total_agorot"], 17699)
        self.assertEqual(vat_label(1800), "18%")
        self.assertEqual(format_money(731600), "₪7,316.00")

    def test_drafting_classification_and_price_extraction(self):
        self.assertEqual(infer_category("בניית אתר תדמית לעסק"), "web")
        self.assertEqual(infer_category("שיפוץ חדר אמבטיה"), "renovation")
        self.assertEqual(infer_category("צילום אירוע משפחתי"), "events")
        self.assertEqual(extract_price_from_text("שיפוץ חדר אמבטיה ב-3,600 ₪"), 360000)
        self.assertEqual(extract_price_from_text("בניית אתר תדמית 4500 ש״ח"), 450000)
        self.assertIsNone(extract_price_from_text("תיאור ללא מחיר"))

    def test_signature_validation(self):
        url = make_png_data_url()
        clean, error = validate_signature_data(url)
        self.assertIsNone(error)
        self.assertTrue(clean.startswith("data:image/png;base64,"))
        for bad in ("", "not-a-data-url", "data:image/jpeg;base64,AAAA", None, 123):
            _, err = validate_signature_data(bad)
            self.assertIsNotNone(err)
        tiny = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 10).decode()
        _, err = validate_signature_data(tiny)
        self.assertIsNotNone(err)


class QuoteClickAppTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test.db")
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "SECRET_KEY": "test-secret-key",
                "SEED_DEMO_COUPON": False,
                "PAYMENT_URL": "https://pay.example.test/checkout",
                "PUBLIC_BASE_URL": "https://quotes.example.test",
                "FREE_QUOTA": 2,
                "VAT_RATE_BP": 1800,
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmpdir.cleanup()

    # ------------------------------------------------------------------ helpers
    def csrf_from(self, response) -> str:
        html = response.get_data(as_text=True)
        match = CSRF_META_RE.search(html)
        self.assertIsNotNone(match, "csrf meta tag missing from page")
        return match.group(1)

    def dashboard_csrf(self, client=None) -> str:
        client = client or self.client
        response = client.get("/dashboard")
        self.assertEqual(response.status_code, 200)
        return self.csrf_from(response)

    def register(self, email="dana@example.co.il", full_name="דנה כהן", password="password123", query=""):
        token = self.csrf_from(self.client.get("/register"))
        return self.client.post(
            "/register" + query,
            data={
                "csrf_token": token,
                "full_name": full_name,
                "email": email,
                "password": password,
                "password_confirm": password,
            },
        )

    def login(self, email="dana@example.co.il", password="password123", query=""):
        token = self.csrf_from(self.client.get("/login"))
        return self.client.post(
            "/login" + query,
            data={"csrf_token": token, "email": email, "password": password},
        )

    def quote_payload(self, **overrides):
        data = {
            "csrf_token": self.dashboard_csrf(),
            "input_mode": "items",
            "business_name": "סטודיו אורית עיצוב",
            "business_phone": "050-1234567",
            "business_email": "hello@studio.co.il",
            "client_name": "מאפיית הגן",
            "client_phone": "052-7654321",
            "client_email": "client@example.co.il",
            "description": "",
            "free_price": "",
            "item_title": ["עיצוב לוגו", "בניית אתר"],
            "item_quantity": ["2", "1"],
            "item_unit": ["יחידה", "פרויקט"],
            "item_price": ["1500", "3200"],
            "validity_days": "30",
            "payment_terms": "מקדמה 50% בחתימה, יתר התשלום עם מסירת העבודה.",
            "warranty_terms": "אחריות לשנה על העבודה ועל החומרים שסופקו על ידי העסק.",
            "notes": "המחיר אינו כולל רכישת דומיין.",
        }
        data.update(overrides)
        return data

    def create_quote(self, **overrides):
        payload = self.quote_payload(**overrides)
        if "csrf_token" in overrides:
            payload["csrf_token"] = overrides["csrf_token"]
        response = self.client.post("/quotes/new", data=payload)
        self.assertEqual(response.status_code, 302, response.get_data(as_text=True)[:400])
        return response

    def quote_id_from(self, response) -> int:
        location = response.headers["Location"]
        match = re.search(r"/quotes/(\d+)", location)
        self.assertIsNotNone(match, location)
        return int(match.group(1))

    def fetchone(self, sql, params=()):
        with self.app.app_context():
            return get_db().execute(sql, params).fetchone()

    def fetchall(self, sql, params=()):
        with self.app.app_context():
            return get_db().execute(sql, params).fetchall()

    def execute(self, sql, params=()):
        with self.app.app_context():
            db = get_db()
            db.execute(sql, params)
            db.commit()

    def add_coupon(self, code="PRO-TEST-2026", days=30, max_uses=5, active=1, expires_at=None):
        self.execute(
            "INSERT INTO coupons (code, days, max_uses, active, expires_at, note, created_at) "
            "VALUES (?, ?, ?, ?, ?, '', ?)",
            (code, days, max_uses, active, expires_at, now_iso()),
        )

    # ------------------------------------------------------------------ public pages
    def test_public_pages_health_and_headers(self):
        landing = self.client.get("/")
        self.assertEqual(landing.status_code, 200)
        html = landing.get_data(as_text=True)
        self.assertIn("הצעה בקליק", html)
        self.assertIn('dir="rtl"', html)
        self.assertIn("₪49", html)
        self.assertIn('name="csrf-token"', html)

        for path in ("/terms", "/privacy", "/login", "/register"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200, path)
            self.assertIn('dir="rtl"', response.get_data(as_text=True), path)

        health = self.client.get("/healthz")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.get_json()["status"], "ok")

        missing = self.client.get("/does-not-exist")
        self.assertEqual(missing.status_code, 404)
        self.assertIn("הדף לא נמצא", missing.get_data(as_text=True))

        csp = landing.headers["Content-Security-Policy"]
        self.assertIn("script-src 'self'", csp)
        self.assertEqual(landing.headers["X-Frame-Options"], "DENY")
        self.assertEqual(landing.headers["X-Content-Type-Options"], "nosniff")

    def test_static_assets_served(self):
        css = self.client.get("/static/css/styles.css")
        self.assertEqual(css.status_code, 200)
        self.assertIn("--ink", css.get_data(as_text=True))
        for asset in (
            "/static/fonts/fonts.css",
            "/static/js/app.js",
            "/static/js/quote-form.js",
            "/static/js/signature.js",
            "/static/js/print.js",
            "/static/favicon.svg",
        ):
            response = self.client.get(asset)
            self.assertEqual(response.status_code, 200, asset)
            response.close()
        css.close()

    # ------------------------------------------------------------------ auth
    def test_register_login_logout_and_redirects(self):
        response = self.register()
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/quotes/new"))

        dashboard = self.client.get("/dashboard")
        self.assertEqual(dashboard.status_code, 200)
        self.assertIn("שלום, דנה", dashboard.get_data(as_text=True))
        self.assertIn("2 מתוך 2", dashboard.get_data(as_text=True))

        # Logged-in users visiting public entry points are redirected.
        self.assertEqual(self.client.get("/").headers["Location"], "/dashboard")
        self.assertEqual(self.client.get("/login").headers["Location"], "/dashboard")
        self.assertEqual(self.client.get("/register").headers["Location"], "/dashboard")

        # Duplicate registration is rejected once logged out.
        token = self.dashboard_csrf()
        self.client.post("/logout", data={"csrf_token": token})
        self.assertEqual(self.client.get("/dashboard").status_code, 302)

        token = self.csrf_from(self.client.get("/register"))
        duplicate = self.client.post(
            "/register",
            data={
                "csrf_token": token,
                "full_name": "אחר",
                "email": "DANA@example.co.il",
                "password": "password123",
                "password_confirm": "password123",
            },
        )
        self.assertEqual(duplicate.status_code, 200)
        self.assertIn("כבר רשומה", duplicate.get_data(as_text=True))

        # Wrong password fails; correct password logs in.
        bad = self.login(password="wrong-password")
        self.assertEqual(bad.status_code, 200)
        self.assertIn("אינם נכונים", bad.get_data(as_text=True))
        good = self.login()
        self.assertEqual(good.status_code, 302)
        self.assertEqual(good.headers["Location"], "/dashboard")

    def test_register_validation_and_safe_next(self):
        token = self.csrf_from(self.client.get("/register"))
        mismatch = self.client.post(
            "/register",
            data={
                "csrf_token": token,
                "full_name": "נועה",
                "email": "noa@example.co.il",
                "password": "password123",
                "password_confirm": "password124",
            },
        )
        self.assertEqual(mismatch.status_code, 200)
        self.assertIn("אינן תואמות", mismatch.get_data(as_text=True))

        short = self.client.post(
            "/register",
            data={
                "csrf_token": token,
                "full_name": "נועה",
                "email": "noa@example.co.il",
                "password": "short",
                "password_confirm": "short",
            },
        )
        self.assertEqual(short.status_code, 200)
        self.assertIn("לפחות 8", short.get_data(as_text=True))

        registered = self.register(email="noa@example.co.il", full_name="נועה לוי", query="?next=/upgrade")
        self.assertEqual(registered.status_code, 302)
        self.assertEqual(registered.headers["Location"], "/upgrade")

        token = self.dashboard_csrf()
        self.client.post("/logout", data={"csrf_token": token})
        open_redirect = self.login(email="noa@example.co.il", query="?next=//evil.example")
        self.assertEqual(open_redirect.status_code, 302)
        self.assertEqual(open_redirect.headers["Location"], "/dashboard")

    def test_csrf_protection_on_forms_and_apis(self):
        bad_login = self.client.post("/login", data={"email": "a@b.co", "password": "whatever123"})
        self.assertEqual(bad_login.status_code, 400)

        self.register()
        json_resp = self.client.post("/api/draft", json={"mode": "free", "description": "עיצוב לוגו"})
        self.assertEqual(json_resp.status_code, 400)
        self.assertIn("error", json_resp.get_json())

        wrong = self.client.post(
            "/api/draft",
            json={"mode": "free", "description": "עיצוב לוגו"},
            headers={"X-CSRF-Token": "wrong-token"},
        )
        self.assertEqual(wrong.status_code, 400)

        # Anonymous API calls receive JSON 401 (with a valid CSRF token) rather than an HTML redirect.
        anon = self.app.test_client()
        anon_token = self.csrf_from(anon.get("/login"))
        draft_anon = anon.post(
            "/api/draft",
            json={"mode": "free", "description": "עיצוב לוגו"},
            headers={"X-CSRF-Token": anon_token},
        )
        self.assertEqual(draft_anon.status_code, 401)
        self.assertIn("error", draft_anon.get_json())

    # ------------------------------------------------------------------ quotes: create, totals, view
    def test_create_items_quote_totals_and_view(self):
        self.register()
        response = self.create_quote()
        location = response.headers["Location"]
        self.assertRegex(location, r"^/quotes/\d+\?created=1$")
        quote_id = self.quote_id_from(response)

        quote = self.fetchone("SELECT * FROM quotes WHERE id = ?", (quote_id,))
        self.assertEqual(quote["subtotal_agorot"], 620000)
        self.assertEqual(quote["vat_agorot"], 111600)
        self.assertEqual(quote["total_agorot"], 731600)
        self.assertEqual(quote["vat_rate_bp"], 1800)
        self.assertEqual(quote["status"], "draft")
        self.assertEqual(quote["category"], "web")
        self.assertRegex(quote["quote_number"], r"^QC-\d{4}-00001$")
        self.assertEqual(quote["valid_until"], (utcnow().date() + __import__("datetime").timedelta(days=30)).isoformat())

        items = self.fetchall("SELECT * FROM quote_items WHERE quote_id = ? ORDER BY position", (quote_id,))
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["line_total_agorot"], 300000)
        self.assertEqual(items[1]["line_total_agorot"], 320000)
        self.assertEqual(items[0]["quantity"], "2")

        user = self.fetchone("SELECT * FROM users WHERE email = ?", ("dana@example.co.il",))
        self.assertEqual(user["quotes_used"], 1)

        view = self.client.get(f"/quotes/{quote_id}?created=1")
        self.assertEqual(view.status_code, 200)
        html = view.get_data(as_text=True)
        self.assertIn("₪7,316.00", html)
        self.assertIn("₪6,200.00", html)
        self.assertIn("₪1,116.00", html)
        self.assertIn("18%", html)
        self.assertNotIn("18%%", html)
        self.assertIn("ההצעה נוצרה בהצלחה", html)
        self.assertIn(f"https://quotes.example.test/q/{quote['share_token']}", html)
        self.assertIn("https://wa.me/972527654321?text=", html)
        self.assertIn("data-open-signature", html)
        self.assertNotIn("18%%", self.client.get(f"/quotes/{quote_id}/print").get_data(as_text=True))

    def test_quote_validation_errors_do_not_consume_quota(self):
        self.register()
        bad_payload = self.quote_payload(
            business_name="",
            business_phone="abc",
            client_name="",
            client_phone="12",
            validity_days="0",
            item_title=["", "x"],
            item_quantity=["0", "abc"],
            item_unit=["יחידה", "לא-קיים"],
            item_price=["abc", ""],
            payment_terms="",
            warranty_terms="קצר",
        )
        response = self.client.post("/quotes/new", data=bad_payload)
        self.assertEqual(response.status_code, 400)
        html = response.get_data(as_text=True)
        for expected in (
            "יש להזין שם עסק",
            "הטלפון של העסק אינו תקין",
            "יש להזין שם לקוח",
            "תוקף ההצעה",
            "תיאור לפריט",
            "הכמות חייבת להיות",
            "מחיר תקין",
            "תנאי האחריות",
        ):
            self.assertIn(expected, html)

        self.assertEqual(self.fetchone("SELECT COUNT(*) AS c FROM quotes")["c"], 0)
        user = self.fetchone("SELECT quotes_used FROM users WHERE email = ?", ("dana@example.co.il",))
        self.assertEqual(user["quotes_used"], 0)

        # A single zero-priced item is rejected with a total error.
        zero_payload = self.quote_payload(
            item_title=["עבודה במתנה"], item_quantity=["1"], item_unit=["יחידה"], item_price=["0"]
        )
        zero_response = self.client.post("/quotes/new", data=zero_payload)
        self.assertEqual(zero_response.status_code, 400)
        self.assertIn("סך ההצעה לפני מע״מ חייב להיות גדול מאפס", zero_response.get_data(as_text=True))

        # Free-text validation: short description and missing price.
        token = self.dashboard_csrf()
        free_bad = self.client.post(
            "/quotes/new",
            data={
                "csrf_token": token,
                "input_mode": "free",
                "business_name": "סטודיו",
                "business_phone": "050-1234567",
                "client_name": "לקוח",
                "description": "אב",
                "free_price": "",
                "validity_days": "30",
                "payment_terms": "",
                "warranty_terms": "",
                "notes": "",
            },
        )
        self.assertEqual(free_bad.status_code, 400)
        free_html = free_bad.get_data(as_text=True)
        self.assertIn("תיאור קצר של השירות", free_html)
        self.assertIn("יש להזין מחיר", free_html)
        self.assertEqual(self.fetchone("SELECT COUNT(*) AS c FROM quotes")["c"], 0)

    def test_free_mode_drafting_category_and_price_from_text(self):
        self.register()
        token = self.dashboard_csrf()
        response = self.client.post(
            "/quotes/new",
            data={
                "csrf_token": token,
                "input_mode": "free",
                "business_name": "סטודיו אורית",
                "business_phone": "050-1234567",
                "client_name": "משפחת לוי",
                "client_phone": "052-7654321",
                "description": "שיפוץ חדר אמבטיה ב-3,600 ₪",
                "free_price": "",
                "validity_days": "14",
                "payment_terms": "",
                "warranty_terms": "",
                "notes": "כולל פירוק הקיים.",
            },
        )
        self.assertEqual(response.status_code, 302, response.get_data(as_text=True)[:400])
        quote_id = self.quote_id_from(response)

        quote = self.fetchone("SELECT * FROM quotes WHERE id = ?", (quote_id,))
        self.assertEqual(quote["input_mode"], "free")
        self.assertEqual(quote["category"], "renovation")
        self.assertEqual(quote["description"], "שיפוץ חדר אמבטיה ב-3,600 ₪")
        self.assertEqual(quote["subtotal_agorot"], 360000)
        self.assertEqual(quote["vat_agorot"], 64800)
        self.assertEqual(quote["total_agorot"], 424800)
        self.assertGreaterEqual(len(quote["payment_terms"]), 40)
        self.assertIn("מקדמה", quote["payment_terms"])
        self.assertGreaterEqual(len(quote["warranty_terms"]), 40)

        item = self.fetchone("SELECT * FROM quote_items WHERE quote_id = ?", (quote_id,))
        self.assertEqual(item["title"], "שיפוץ חדר אמבטיה ב-3,600 ₪")
        self.assertEqual(item["unit"], "פרויקט")
        self.assertEqual(item["unit_price_agorot"], 360000)

        view_html = self.client.get(f"/quotes/{quote_id}").get_data(as_text=True)
        self.assertIn("שיפוצים, בנייה ותחזוקת הבית", view_html)
        self.assertIn("₪4,248.00", view_html)

        # Explicit free price wins over text extraction; category web.
        second = self.client.post(
            "/quotes/new",
            data={
                "csrf_token": self.dashboard_csrf(),
                "input_mode": "free",
                "business_name": "סטודיו אורית",
                "business_phone": "050-1234567",
                "client_name": "חנות פרחים",
                "description": "בניית אתר תדמית לעסק עם 4 עמודים",
                "free_price": "4,500",
                "validity_days": "30",
                "payment_terms": "תשלום מלא עם אישור ההצעה.",
                "warranty_terms": "אחריות על באגים במשך 6 חודשים.",
                "notes": "",
            },
        )
        self.assertEqual(second.status_code, 302)
        second_id = self.quote_id_from(second)
        second_quote = self.fetchone("SELECT * FROM quotes WHERE id = ?", (second_id,))
        self.assertEqual(second_quote["category"], "web")
        self.assertEqual(second_quote["subtotal_agorot"], 450000)
        self.assertEqual(second_quote["vat_agorot"], 81000)
        self.assertEqual(second_quote["total_agorot"], 531000)

    # ------------------------------------------------------------------ quota + paywall
    def test_free_quota_two_quotes_then_paywall(self):
        self.register()
        first = self.create_quote()
        second = self.create_quote(client_name="לקוח שני")
        self.assertNotEqual(first.headers["Location"], second.headers["Location"])
        self.assertEqual(self.fetchone("SELECT quotes_used FROM users")["quotes_used"], 2)

        # GET and POST for a third quote both redirect to the upgrade page.
        get_blocked = self.client.get("/quotes/new")
        self.assertEqual(get_blocked.status_code, 302)
        self.assertIn("/upgrade?reason=limit", get_blocked.headers["Location"])

        payload = self.quote_payload()
        payload["csrf_token"] = self.dashboard_csrf()
        post_blocked = self.client.post("/quotes/new", data=payload)
        self.assertEqual(post_blocked.status_code, 302)
        self.assertIn("/upgrade?reason=limit", post_blocked.headers["Location"])
        self.assertEqual(self.fetchone("SELECT COUNT(*) AS c FROM quotes")["c"], 2)

        upgrade = self.client.get("/upgrade?reason=limit")
        self.assertEqual(upgrade.status_code, 200)
        upgrade_html = upgrade.get_data(as_text=True)
        self.assertIn("הגעתם למכסת 2 ההצעות החינמיות", upgrade_html)
        self.assertIn("https://pay.example.test/checkout", upgrade_html)
        self.assertIn('action="/billing/redeem"', upgrade_html)

        # Dashboard shows the quota banner and disables the "new quote" CTA.
        dashboard_html = self.client.get("/dashboard").get_data(as_text=True)
        self.assertIn("מיציתם את 2 ההצעות החינמיות", dashboard_html)
        self.assertIn("/upgrade?reason=limit", dashboard_html)

        # Existing quotes stay fully usable: view, edit, print.
        first_id = self.quote_id_from(first)
        for url in (f"/quotes/{first_id}", f"/quotes/{first_id}/edit", f"/quotes/{first_id}/print"):
            self.assertEqual(self.client.get(url).status_code, 200, url)

        # Deleting a quote does not restore quota.
        token = self.dashboard_csrf()
        deleted = self.client.post(f"/quotes/{first_id}/delete", data={"csrf_token": token})
        self.assertEqual(deleted.status_code, 302)
        self.assertEqual(self.fetchone("SELECT COUNT(*) AS c FROM quotes")["c"], 1)
        self.assertEqual(self.fetchone("SELECT quotes_used FROM users")["quotes_used"], 2)
        self.assertIn("/upgrade?reason=limit", self.client.get("/quotes/new").headers["Location"])

    # ------------------------------------------------------------------ edit
    def test_edit_updates_totals_without_consuming_quota(self):
        self.register()
        created = self.create_quote()
        quote_id = self.quote_id_from(created)
        self.assertEqual(self.fetchone("SELECT quotes_used FROM users")["quotes_used"], 1)

        form = self.client.get(f"/quotes/{quote_id}/edit")
        self.assertEqual(form.status_code, 200)
        self.assertIn("עריכת הצעת מחיר", form.get_data(as_text=True))

        payload = self.quote_payload(
            csrf_token=self.dashboard_csrf(),
            client_name="מאפיית הגן המחודשת",
            item_title=["עיצוב לוגו"],
            item_quantity=["1"],
            item_unit=["יחידה"],
            item_price=["1000"],
            validity_days="10",
        )
        updated = self.client.post(f"/quotes/{quote_id}/edit", data=payload)
        self.assertEqual(updated.status_code, 302)
        self.assertEqual(updated.headers["Location"], f"/quotes/{quote_id}")

        quote = self.fetchone("SELECT * FROM quotes WHERE id = ?", (quote_id,))
        self.assertEqual(quote["client_name"], "מאפיית הגן המחודשת")
        self.assertEqual(quote["subtotal_agorot"], 100000)
        self.assertEqual(quote["vat_agorot"], 18000)
        self.assertEqual(quote["total_agorot"], 118000)
        self.assertEqual(quote["validity_days"], 10)
        self.assertEqual(len(self.fetchall("SELECT * FROM quote_items WHERE quote_id = ?", (quote_id,))), 1)
        self.assertEqual(self.fetchone("SELECT quotes_used FROM users")["quotes_used"], 1)

        # Invalid edit returns 400 and keeps the previous values.
        bad = self.client.post(f"/quotes/{quote_id}/edit", data=self.quote_payload(business_name=""))
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(self.fetchone("SELECT business_name FROM quotes WHERE id = ?", (quote_id,))["business_name"], "סטודיו אורית עיצוב")

    # ------------------------------------------------------------------ coupons / Pro
    def test_coupon_redemption_unlocks_pro_and_unlimited_quotes(self):
        self.register()
        first = self.create_quote()
        self.create_quote()
        self.assertEqual(self.client.get("/quotes/new").status_code, 302)

        # Invalid coupon.
        token = self.dashboard_csrf()
        bad = self.client.post("/billing/redeem", data={"csrf_token": token, "code": "NOPE"}, follow_redirects=True)
        self.assertEqual(bad.status_code, 200)
        self.assertIn("קוד הקופון אינו תקין", bad.get_data(as_text=True))
        self.assertEqual(self.fetchone("SELECT plan FROM users")["plan"], "free")

        self.add_coupon(code="PRO-TEST-2026", days=30, max_uses=2)

        # Coupon codes are case-insensitive and spaces are trimmed.
        token = self.dashboard_csrf()
        redeemed = self.client.post(
            "/billing/redeem", data={"csrf_token": token, "code": "  pro-test-2026 "}, follow_redirects=True
        )
        self.assertEqual(redeemed.status_code, 200)
        self.assertIn("מנוי Pro נפתח", redeemed.get_data(as_text=True))

        user = self.fetchone("SELECT * FROM users")
        self.assertEqual(user["plan"], "pro")
        until = parse_iso(user["pro_until"])
        self.assertIsNotNone(until)
        days_left = (until - utcnow()).total_seconds() / 86400
        self.assertTrue(29.5 < days_left <= 30.1, days_left)

        coupon = self.fetchone("SELECT * FROM coupons WHERE code = ?", ("PRO-TEST-2026",))
        self.assertEqual(coupon["used_count"], 1)

        # Don't count existing quotes against Pro; third quote now succeeds.
        third = self.create_quote(client_name="לקוח שלישי")
        self.assertIn("?created=1", third.headers["Location"])
        fourth = self.create_quote(client_name="לקוח רביעי")
        self.assertIn("?created=1", fourth.headers["Location"])

        # Same user cannot redeem the same coupon twice.
        token = self.dashboard_csrf()
        again = self.client.post(
            "/billing/redeem", data={"csrf_token": token, "code": "PRO-TEST-2026"}, follow_redirects=True
        )
        self.assertIn("כבר מימשתם", again.get_data(as_text=True))
        self.assertEqual(self.fetchone("SELECT used_count FROM coupons WHERE code = ?", ("PRO-TEST-2026",))["used_count"], 1)

        # Upgrade page shows active Pro state and unlimited badges.
        upgrade_html = self.client.get("/upgrade").get_data(as_text=True)
        self.assertIn("מנוי Pro פעיל", upgrade_html)
        self.assertNotIn("https://pay.example.test/checkout", upgrade_html)
        dashboard_html = self.client.get("/dashboard").get_data(as_text=True)
        self.assertIn("Pro", dashboard_html)
        self.assertNotIn("שדרוג ל-Pro", dashboard_html)

    def test_coupon_limits_expiry_and_inactive(self):
        self.register()
        self.add_coupon(code="ONE-USE", days=7, max_uses=1)
        self.add_coupon(code="EXPIRED", days=7, max_uses=5, expires_at="2020-01-01T00:00:00+00:00")
        self.add_coupon(code="INACTIVE", days=7, max_uses=5, active=0)

        token = self.dashboard_csrf()
        expired = self.client.post("/billing/redeem", data={"csrf_token": token, "code": "EXPIRED"}, follow_redirects=True)
        self.assertIn("תוקף קוד הקופון פג", expired.get_data(as_text=True))
        inactive = self.client.post("/billing/redeem", data={"csrf_token": token, "code": "INACTIVE"}, follow_redirects=True)
        self.assertIn("קוד הקופון אינו תקין", inactive.get_data(as_text=True))

        first_user = self.client.post("/billing/redeem", data={"csrf_token": token, "code": "ONE-USE"}, follow_redirects=True)
        self.assertIn("מנוי Pro נפתח", first_user.get_data(as_text=True))

        # A second user cannot reuse a fully redeemed coupon.
        second_client = self.app.test_client()
        reg_token = self.csrf_from(second_client.get("/register"))
        second_client.post(
            "/register",
            data={
                "csrf_token": reg_token,
                "full_name": "יוסי",
                "email": "yossi@example.co.il",
                "password": "password123",
                "password_confirm": "password123",
            },
        )
        token2 = self.csrf_from(second_client.get("/dashboard"))
        used_up = second_client.post("/billing/redeem", data={"csrf_token": token2, "code": "ONE-USE"}, follow_redirects=True)
        self.assertIn("כבר מוצה במלואו", used_up.get_data(as_text=True))
        self.assertEqual(
            self.fetchone("SELECT plan FROM users WHERE email = ?", ("yossi@example.co.il",))["plan"], "free"
        )
        self.assertEqual(self.fetchone("SELECT used_count FROM coupons WHERE code = ?", ("ONE-USE",))["used_count"], 1)

    def test_expired_pro_plan_falls_back_to_free_rules(self):
        self.register()
        self.add_coupon(code="SHORT-PRO", days=7, max_uses=3)
        token = self.dashboard_csrf()
        self.client.post("/billing/redeem", data={"csrf_token": token, "code": "SHORT-PRO"})

        # Simulate an expired subscription and two already-used free quotes.
        self.execute(
            "UPDATE users SET pro_until = ?, quotes_used = 2 WHERE email = ?",
            ("2020-01-01T00:00:00+00:00", "dana@example.co.il"),
        )
        self.assertEqual(self.client.get("/quotes/new").status_code, 302)
        self.assertIn("/upgrade?reason=limit", self.client.get("/quotes/new").headers["Location"])

        # Another coupon extends from now (not from the old expired date).
        self.add_coupon(code="REACTIVATE", days=10, max_uses=1)
        token = self.dashboard_csrf()
        renewed = self.client.post("/billing/redeem", data={"csrf_token": token, "code": "REACTIVATE"}, follow_redirects=True)
        self.assertIn("מנוי Pro נפתח", renewed.get_data(as_text=True))
        user = self.fetchone("SELECT * FROM users WHERE email = ?", ("dana@example.co.il",))
        self.assertEqual(user["plan"], "pro")
        days_left = (parse_iso(user["pro_until"]) - utcnow()).total_seconds() / 86400
        self.assertTrue(9.5 < days_left <= 10.1, days_left)

    # ------------------------------------------------------------------ isolation
    def test_owner_isolation_between_users(self):
        self.register(email="owner@example.co.il", full_name="בעלים")
        created = self.create_quote()
        quote_id = self.quote_id_from(created)

        other = self.app.test_client()
        reg_token = self.csrf_from(other.get("/register"))
        other.post(
            "/register",
            data={
                "csrf_token": reg_token,
                "full_name": "מתחרה",
                "email": "other@example.co.il",
                "password": "password123",
                "password_confirm": "password123",
            },
        )
        other_token = self.csrf_from(other.get("/dashboard"))

        for url in (
            f"/quotes/{quote_id}",
            f"/quotes/{quote_id}/edit",
            f"/quotes/{quote_id}/print",
        ):
            self.assertEqual(other.get(url).status_code, 404, url)

        self.assertEqual(
            other.post(f"/quotes/{quote_id}/delete", data={"csrf_token": other_token}).status_code, 404
        )
        self.assertEqual(
            other.post(
                f"/quotes/{quote_id}/edit",
                data={
                    "csrf_token": other_token,
                    "input_mode": "items",
                    "business_name": "פריצה",
                    "business_phone": "050-1234567",
                    "client_name": "פריצה",
                    "item_title": ["פריצה"],
                    "item_quantity": ["1"],
                    "item_unit": ["יחידה"],
                    "item_price": ["1"],
                    "validity_days": "30",
                    "payment_terms": "תנאי תשלום כלשהם לצורך הבדיקה.",
                    "warranty_terms": "תנאי אחריות כלשהם לצורך הבדיקה.",
                },
            ).status_code,
            404,
        )
        self.assertEqual(
            other.post(
                f"/api/quotes/{quote_id}/signature",
                json={"signature": make_png_data_url(), "signed_by": "מתחרה"},
                headers={"X-CSRF-Token": other_token},
            ).status_code,
            404,
        )
        self.assertEqual(
            other.post(f"/api/quotes/{quote_id}/sent", headers={"X-CSRF-Token": other_token}).status_code, 404
        )

        quote = self.fetchone("SELECT * FROM quotes WHERE id = ?", (quote_id,))
        self.assertEqual(quote["business_name"], "סטודיו אורית עיצוב")
        self.assertIsNone(quote["signature_data"])

        # The public share link remains readable by anyone with the token.
        public = other.get(f"/q/{quote['share_token']}")
        self.assertEqual(public.status_code, 200)
        self.assertEqual(public.headers.get("X-Robots-Tag"), "noindex, nofollow")

    # ------------------------------------------------------------------ signature + public
    def test_owner_signature_mark_sent_and_print(self):
        self.register()
        created = self.create_quote()
        quote_id = self.quote_id_from(created)
        quote = self.fetchone("SELECT * FROM quotes WHERE id = ?", (quote_id,))
        signature = make_png_data_url()

        # Missing CSRF.
        self.assertEqual(
            self.client.post(f"/api/quotes/{quote_id}/signature", json={"signature": signature}).status_code,
            400,
        )
        token = self.dashboard_csrf()
        # Invalid signature.
        bad = self.client.post(
            f"/api/quotes/{quote_id}/signature",
            json={"signature": "data:image/png;base64,AAAA", "signed_by": "מאפיית הגן"},
            headers={"X-CSRF-Token": token},
        )
        self.assertEqual(bad.status_code, 400)
        self.assertIn("error", bad.get_json())
        # Too-short signer name falls back to client name; explicit short name is rejected.
        short_name = self.client.post(
            f"/api/quotes/{quote_id}/signature",
            json={"signature": signature, "signed_by": "א"},
            headers={"X-CSRF-Token": token},
        )
        self.assertEqual(short_name.status_code, 400)

        # Valid signature.
        signed = self.client.post(
            f"/api/quotes/{quote_id}/signature",
            json={"signature": signature, "signed_by": "  מאפיית   הגן  "},
            headers={"X-CSRF-Token": token},
        )
        self.assertEqual(signed.status_code, 200)
        body = signed.get_json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["status"], "signed")
        self.assertEqual(body["signed_by"], "מאפיית הגן")

        quote = self.fetchone("SELECT * FROM quotes WHERE id = ?", (quote_id,))
        self.assertEqual(quote["status"], "signed")
        self.assertEqual(quote["signed_by"], "מאפיית הגן")
        self.assertIsNotNone(quote["signed_at"])
        self.assertTrue(quote["signature_data"].startswith("data:image/png;base64,"))

        view_html = self.client.get(f"/quotes/{quote_id}?signed=1").get_data(as_text=True)
        self.assertIn("ההצעה נחתמה דיגיטלית!", view_html)
        self.assertIn('alt="חתימה דיגיטלית של מאפיית הגן"', view_html)
        self.assertIn("נחתם דיגיטלית", view_html)

        # Mark-sent keeps "signed" status and records sent_at.
        self.assertEqual(self.client.post(f"/api/quotes/{quote_id}/sent").status_code, 400)
        sent = self.client.post(f"/api/quotes/{quote_id}/sent", headers={"X-CSRF-Token": token})
        self.assertEqual(sent.status_code, 200)
        self.assertEqual(sent.get_json()["status"], "signed")
        quote = self.fetchone("SELECT * FROM quotes WHERE id = ?", (quote_id,))
        self.assertIsNotNone(quote["sent_at"])

        # Print view carries auto-print flag and the embedded signature.
        printed = self.client.get(f"/quotes/{quote_id}/print")
        self.assertEqual(printed.status_code, 200)
        print_html = printed.get_data(as_text=True)
        self.assertIn('data-auto-print="1"', print_html)
        self.assertIn("js/print.js", print_html)
        self.assertIn("data:image/png;base64,", print_html)
        self.assertIn("₪7,316.00", print_html)

        # Editing a signed quote resets the signature and status to draft.
        token = self.dashboard_csrf()
        edited = self.client.post(
            f"/quotes/{quote_id}/edit", data=self.quote_payload(csrf_token=token, item_price=["1500", "3200"]), follow_redirects=True
        )
        self.assertEqual(edited.status_code, 200)
        self.assertIn("החתימה הקודמת אופסה", edited.get_data(as_text=True))
        quote = self.fetchone("SELECT * FROM quotes WHERE id = ?", (quote_id,))
        self.assertEqual(quote["status"], "draft")
        self.assertIsNone(quote["signature_data"])
        self.assertIsNone(quote["signed_by"])
        self.assertIsNone(quote["signed_at"])
        self.assertIsNone(quote["sent_at"])

    def test_draft_quote_mark_sent_transitions_to_sent(self):
        self.register()
        created = self.create_quote()
        quote_id = self.quote_id_from(created)
        token = self.dashboard_csrf()
        sent = self.client.post(f"/api/quotes/{quote_id}/sent", headers={"X-CSRF-Token": token})
        self.assertEqual(sent.status_code, 200)
        self.assertEqual(sent.get_json()["status"], "sent")
        quote = self.fetchone("SELECT * FROM quotes WHERE id = ?", (quote_id,))
        self.assertEqual(quote["status"], "sent")
        self.assertIsNotNone(quote["sent_at"])
        self.assertIn("נשלחה", self.client.get(f"/quotes/{quote_id}").get_data(as_text=True))

    def test_public_quote_view_and_client_signature(self):
        self.register()
        created = self.create_quote()
        quote_id = self.quote_id_from(created)
        quote = self.fetchone("SELECT * FROM quotes WHERE id = ?", (quote_id,))

        visitor = self.app.test_client()
        page = visitor.get(f"/q/{quote['share_token']}")
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn("הצעת מחיר", html)
        self.assertIn("סטודיו אורית עיצוב", html)
        self.assertIn("₪7,316.00", html)
        self.assertIn("data-open-signature", html)
        self.assertIn("data-print-trigger", html)
        self.assertIn("https://quotes.example.test/q/" + quote["share_token"], html)

        token = self.csrf_from(page)
        endpoint = f"/api/public/quotes/{quote['share_token']}/signature"
        headers = {"X-CSRF-Token": token}

        # Invalid token and invalid signatures.
        self.assertEqual(
            visitor.post("/api/public/quotes/not-a-real-token-123456/signature", json={"signature": make_png_data_url()}, headers=headers).status_code,
            404,
        )
        no_csrf = self.app.test_client()
        no_csrf.get(f"/q/{quote['share_token']}")
        self.assertEqual(
            no_csrf.post(endpoint, json={"signature": make_png_data_url(), "signed_by": "מאפיית הגן"}).status_code,
            400,
        )
        bad_sig = visitor.post(endpoint, json={"signature": "data:image/png;base64,AAAA", "signed_by": "מאפיית הגן"}, headers=headers)
        self.assertEqual(bad_sig.status_code, 400)
        still_unsigned = self.fetchone("SELECT status, signature_data FROM quotes WHERE id = ?", (quote_id,))
        self.assertEqual(still_unsigned["status"], "draft")
        self.assertIsNone(still_unsigned["signature_data"])

        # Valid public signature.
        signature = make_png_data_url()
        signed = visitor.post(endpoint, json={"signature": signature, "signed_by": "מאפיית הגן"}, headers=headers)
        self.assertEqual(signed.status_code, 200, signed.get_data(as_text=True))
        self.assertTrue(signed.get_json()["ok"])
        quote = self.fetchone("SELECT * FROM quotes WHERE id = ?", (quote_id,))
        self.assertEqual(quote["status"], "signed")
        self.assertEqual(quote["signed_by"], "מאפיית הגן")
        self.assertTrue(quote["signature_data"].startswith("data:image/png;base64,"))

        # Already signed -> 409 and signature stays unchanged.
        second = visitor.post(endpoint, json={"signature": signature, "signed_by": "מישהו אחר"}, headers=headers)
        self.assertEqual(second.status_code, 409)
        self.assertIn("כבר נחתמה", second.get_json()["error"])
        after = self.fetchone("SELECT signed_by FROM quotes WHERE id = ?", (quote_id,))
        self.assertEqual(after["signed_by"], "מאפיית הגן")

        signed_page = visitor.get(f"/q/{quote['share_token']}?signed=1")
        signed_html = signed_page.get_data(as_text=True)
        self.assertIn("ההצעה נחתמה בהצלחה!", signed_html)
        self.assertIn('alt="חתימה דיגיטלית של מאפיית הגן"', signed_html)
        self.assertNotIn("data-open-signature", signed_html)

        # Unknown token -> 404 and noindex header.
        missing = visitor.get("/q/totally-unknown-token-1234567890")
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.headers.get("X-Robots-Tag"), "noindex, nofollow")

    # ------------------------------------------------------------------ API drafting
    def test_api_draft_free_and_items_modes(self):
        self.register()
        token = self.dashboard_csrf()
        response = self.client.post(
            "/api/draft",
            json={"mode": "free", "description": "עיצוב לוגו ומיתוג מחדש לעסק", "price": "2,500"},
            headers={"X-CSRF-Token": token},
        )
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data["category"], "design")
        self.assertIn("עיצוב גרפי", data["category_label"])
        self.assertGreater(len(data["payment_terms"]), 40)
        self.assertGreater(len(data["warranty_terms"]), 40)
        self.assertEqual(data["amount_agorot"], 250000)

        items = self.client.post(
            "/api/draft",
            json={
                "mode": "items",
                "items": [
                    {"title": "בניית אתר תדמית", "quantity": "2", "price": "3000"},
                    {"title": "אחסון ודומיין", "quantity": "1", "price": "500"},
                ],
            },
            headers={"X-CSRF-Token": token},
        )
        self.assertEqual(items.status_code, 200)
        item_data = items.get_json()
        self.assertEqual(item_data["category"], "web")
        self.assertEqual(item_data["amount_agorot"], 650000)

        empty = self.client.post(
            "/api/draft", json={"mode": "free", "description": ""}, headers={"X-CSRF-Token": token}
        )
        self.assertEqual(empty.status_code, 200)
        self.assertEqual(empty.get_json()["payment_terms"], "")
        self.assertIsNone(empty.get_json()["amount_agorot"])

    # ------------------------------------------------------------------ CLI
    def test_cli_creates_and_lists_coupons(self):
        runner = self.app.test_cli_runner()
        created = runner.invoke(args=["create-coupon", "--code", "CLI-CODE", "--days", "7", "--max-uses", "2"])
        self.assertEqual(created.exit_code, 0, created.output)
        self.assertIn("CLI-CODE", created.output)
        row = self.fetchone("SELECT * FROM coupons WHERE code = ?", ("CLI-CODE",))
        self.assertEqual(row["days"], 7)
        self.assertEqual(row["max_uses"], 2)

        duplicate = runner.invoke(args=["create-coupon", "--code", "CLI-CODE"])
        self.assertNotEqual(duplicate.exit_code, 0)

        listed = runner.invoke(args=["list-coupons"])
        self.assertEqual(listed.exit_code, 0)
        self.assertIn("CLI-CODE", listed.output)


class DeployConfigTests(unittest.TestCase):
    """Cloud readiness: Render start command, URL fallback and DB directory creation."""

    def test_procfile_requirements_and_render_blueprint(self):
        from pathlib import Path

        root = Path(__file__).resolve().parent.parent
        self.assertEqual((root / "Procfile").read_text(encoding="utf-8").strip(), "web: gunicorn app:app")
        requirements = (root / "requirements.txt").read_text(encoding="utf-8")
        self.assertRegex(requirements, r"(?m)^gunicorn==\d+\.\d+\.\d+$")
        self.assertTrue((root / "gunicorn.conf.py").is_file())
        blueprint = (root / "render.yaml").read_text(encoding="utf-8")
        self.assertIn("runtime: python", blueprint)
        self.assertIn("plan: free", blueprint)
        self.assertIn("startCommand: gunicorn app:app", blueprint)
        self.assertIn("healthCheckPath: /healthz", blueprint)

    def test_render_external_url_and_nested_database_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            nested_db = os.path.join(tmp, "fresh", "data", "quoteclick.db")
            env = {
                "PUBLIC_BASE_URL": "",
                "RENDER_EXTERNAL_URL": "https://quoteclick.onrender.com/",
                "DATABASE_PATH": nested_db,
            }
            with mock.patch.dict(os.environ, env):
                app = create_app({"TESTING": True, "SECRET_KEY": "test-secret", "SEED_DEMO_COUPON": False})
            self.assertEqual(app.config["PUBLIC_BASE_URL"], "https://quoteclick.onrender.com")
            self.assertTrue(os.path.isfile(nested_db))

            client = app.test_client()
            reg_token = self._csrf(client.get("/register"))
            client.post(
                "/register",
                data={
                    "csrf_token": reg_token,
                    "full_name": "דנה",
                    "email": "render@example.co.il",
                    "password": "password123",
                    "password_confirm": "password123",
                },
            )
            form_token = self._csrf(client.get("/quotes/new"))
            created = client.post(
                "/quotes/new",
                data={
                    "csrf_token": form_token,
                    "input_mode": "free",
                    "business_name": "סטודיו",
                    "business_phone": "050-1234567",
                    "client_name": "לקוח",
                    "client_phone": "052-7654321",
                    "description": "בניית אתר תדמית לעסק",
                    "free_price": "4500",
                    "validity_days": "30",
                    "payment_terms": "",
                    "warranty_terms": "",
                    "notes": "",
                },
            )
            self.assertEqual(created.status_code, 302)
            view = client.get(created.headers["Location"])
            self.assertEqual(view.status_code, 200)
            self.assertIn("https://quoteclick.onrender.com/q/", view.get_data(as_text=True))

            # Without either env var, links fall back to the request host.
            with mock.patch.dict(os.environ, {"PUBLIC_BASE_URL": "", "RENDER_EXTERNAL_URL": ""}):
                app2 = create_app({"TESTING": True, "SECRET_KEY": "test-secret", "SEED_DEMO_COUPON": False})
            self.assertEqual(app2.config["PUBLIC_BASE_URL"], "")

    @staticmethod
    def _csrf(response) -> str:
        match = CSRF_META_RE.search(response.get_data(as_text=True))
        assert match, "csrf meta tag missing"
        return match.group(1)


if __name__ == "__main__":
    unittest.main()
