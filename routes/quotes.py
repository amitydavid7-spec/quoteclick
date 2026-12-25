"""Quote creation, editing, preview, print, sharing and e-signature."""
from __future__ import annotations

import re
import secrets
from datetime import timedelta
from decimal import Decimal
from urllib.parse import quote as url_quote

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)

from db import get_db
from drafting import (
    CATEGORY_MAP,
    OTHER_LABEL,
    category_label,
    draft_terms,
    extract_price_from_text,
    infer_category,
)
from helpers import (
    ISRAEL_TZ,
    format_date,
    format_datetime_he,
    israel_now,
    israel_today,
    normalize_israeli_phone,
    now_iso,
    parse_iso,
    quota_left,
)
from money import (
    agorot_to_input,
    calc_totals,
    format_money,
    parse_money_to_agorot,
    parse_quantity,
    quantity_to_storage,
)
from security import login_required, require_quote_creation_allowed
from signatures import validate_signature_data

bp = Blueprint("quotes", __name__)

MAX_ITEMS = 40
UNITS = ("יחידה", "פרויקט", "שעה", "יום", "חודש", "מ״ר", "מנה", "ק״ג", "קילומטר", "מפגש")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
PHONE_RE = re.compile(r"^[0-9+\-() .]{7,20}$")
DEFAULT_TERMS = draft_terms("", None)


# ---------------------------------------------------------------------------
# Small text and formatting helpers
# ---------------------------------------------------------------------------
def _s(value) -> str:
    return " ".join(str(value or "").replace("\xa0", " ").split())


def _multiline(value) -> str:
    text = str(value or "").replace("\r\n", "\n").replace("\r", "\n").replace("\xa0", " ")
    lines = [line.strip() for line in text.split("\n")]
    cleaned: list[str] = []
    for line in lines:
        if line == "" and (not cleaned or cleaned[-1] == ""):
            continue
        cleaned.append(line)
    return "\n".join(cleaned).strip()


def _valid_phone(value: str) -> bool:
    digits = sum(ch.isdigit() for ch in value)
    return bool(PHONE_RE.fullmatch(value)) and digits >= 9


def _valid_email(value: str) -> bool:
    return len(value) <= 254 and bool(EMAIL_RE.fullmatch(value))


def _public_url(quote_row) -> str:
    base = current_app.config.get("PUBLIC_BASE_URL", "").rstrip("/")
    if base:
        return f"{base}{url_for('public.public_quote', token=quote_row['share_token'])}"
    return url_for("public.public_quote", token=quote_row["share_token"], _external=True)


def build_whatsapp_url(quote_row, public_url: str) -> str:
    phone = normalize_israeli_phone(quote_row["client_phone"])
    text = (
        f"שלום {quote_row['client_name']},\n"
        f"מצורפת הצעת המחיר מ{quote_row['business_name']} על סך {format_money(quote_row['total_agorot'])} (כולל מע״מ).\n"
        f"לצפייה, להורדה ולחתימה דיגיטלית:\n{public_url}\n"
        f"ההצעה בתוקף עד {format_date(quote_row['valid_until'])}.\n"
        "תודה!"
    )
    base = f"https://wa.me/{phone}" if phone else "https://wa.me/"
    return f"{base}?text={url_quote(text)}"


def _quote_base_date(quote_row):
    created = parse_iso(quote_row["created_at"])
    if created is None:
        return israel_today()
    return created.astimezone(ISRAEL_TZ).date()


# ---------------------------------------------------------------------------
# Data access
# ---------------------------------------------------------------------------
def _get_owned_quote(quote_id: int):
    row = get_db().execute(
        "SELECT * FROM quotes WHERE id = ? AND user_id = ?", (quote_id, g.user["id"])
    ).fetchone()
    if row is None:
        abort(404)
    return row


def _load_items(quote_id: int):
    return get_db().execute(
        "SELECT * FROM quote_items WHERE quote_id = ? ORDER BY position, id", (quote_id,)
    ).fetchall()


def _blank_item() -> dict:
    return {"title": "", "quantity": "1", "unit": "יחידה", "unit_price": ""}


def _default_state() -> dict:
    db = get_db()
    latest = db.execute(
        "SELECT business_name, business_phone, business_email FROM quotes WHERE user_id = ? ORDER BY id DESC LIMIT 1",
        (g.user["id"],),
    ).fetchone()
    display_name = (g.user["full_name"] or "").strip()
    return {
        "business_name": latest["business_name"] if latest else display_name,
        "business_phone": latest["business_phone"] if latest else "",
        "business_email": latest["business_email"] if latest else g.user["email"],
        "client_name": "",
        "client_phone": "",
        "client_email": "",
        "input_mode": "items",
        "description": "",
        "free_price": "",
        "items": [_blank_item()],
        "validity_days": "30",
        "payment_terms": DEFAULT_TERMS["payment_terms"],
        "warranty_terms": DEFAULT_TERMS["warranty_terms"],
        "notes": "",
    }


def _state_from_quote(quote_row, items) -> dict:
    return {
        "business_name": quote_row["business_name"],
        "business_phone": quote_row["business_phone"],
        "business_email": quote_row["business_email"],
        "client_name": quote_row["client_name"],
        "client_phone": quote_row["client_phone"],
        "client_email": quote_row["client_email"],
        "input_mode": quote_row["input_mode"],
        "description": quote_row["description"],
        "free_price": agorot_to_input(items[0]["unit_price_agorot"]) if items else "",
        "items": [
            {
                "title": item["title"],
                "quantity": item["quantity"],
                "unit": item["unit"],
                "unit_price": agorot_to_input(item["unit_price_agorot"]),
            }
            for item in items
        ]
        or [_blank_item()],
        "validity_days": str(quote_row["validity_days"]),
        "payment_terms": quote_row["payment_terms"],
        "warranty_terms": quote_row["warranty_terms"],
        "notes": quote_row["notes"],
    }


# ---------------------------------------------------------------------------
# Form parsing & validation
# ---------------------------------------------------------------------------
def parse_quote_submission(form, base_date) -> dict:
    errors: list[str] = []
    error_fields: set[str] = set()

    def fail(field: str, message: str):
        errors.append(message)
        error_fields.add(field)

    state = {
        "business_name": _s(form.get("business_name")),
        "business_phone": _s(form.get("business_phone")),
        "business_email": _s(form.get("business_email")).lower(),
        "client_name": _s(form.get("client_name")),
        "client_phone": _s(form.get("client_phone")),
        "client_email": _s(form.get("client_email")).lower(),
        "input_mode": form.get("input_mode") if form.get("input_mode") in {"items", "free"} else "items",
        "description": _s(form.get("description")),
        "free_price": _s(form.get("free_price")),
        "items": [],
        "validity_days": _s(form.get("validity_days")) or "30",
        "payment_terms": _multiline(form.get("payment_terms")),
        "warranty_terms": _multiline(form.get("warranty_terms")),
        "notes": _multiline(form.get("notes")),
    }

    # ----- Contact fields -----
    if not state["business_name"]:
        fail("business_name", "יש להזין שם עסק.")
    elif len(state["business_name"]) > 120:
        fail("business_name", "שם העסק ארוך מדי (עד 120 תווים).")

    if not state["business_phone"]:
        fail("business_phone", "יש להזין טלפון של העסק.")
    elif not _valid_phone(state["business_phone"]):
        fail("business_phone", "מספר הטלפון של העסק אינו תקין (לדוגמה: 050-1234567).")

    if state["business_email"] and not _valid_email(state["business_email"]):
        fail("business_email", "כתובת האימייל של העסק אינה תקינה.")

    if not state["client_name"]:
        fail("client_name", "יש להזין שם לקוח.")
    elif len(state["client_name"]) > 120:
        fail("client_name", "שם הלקוח ארוך מדי (עד 120 תווים).")

    if state["client_phone"] and not _valid_phone(state["client_phone"]):
        fail("client_phone", "מספר הטלפון של הלקוח אינו תקין (לדוגמה: 050-1234567).")

    if state["client_email"] and not _valid_email(state["client_email"]):
        fail("client_email", "כתובת האימייל של הלקוח אינה תקינה.")

    # ----- Validity -----
    validity_days = 30
    try:
        validity_days = int(state["validity_days"])
        if not 1 <= validity_days <= 365:
            raise ValueError
    except (TypeError, ValueError):
        fail("validity_days", "תוקף ההצעה חייב להיות בין 1 ל-365 ימים.")
        validity_days = 30

    # ----- Raw item rows are always kept in state so the browser can toggle modes -----
    titles = form.getlist("item_title")
    quantities = form.getlist("item_quantity")
    units = form.getlist("item_unit")
    prices = form.getlist("item_price")
    row_count = max(len(titles), len(quantities), len(units), len(prices))
    for index in range(min(row_count, MAX_ITEMS + 1)):
        title = _s(titles[index] if index < len(titles) else "")
        quantity = _s(quantities[index] if index < len(quantities) else "1") or "1"
        unit = _s(units[index] if index < len(units) else "יחידה")
        if unit not in UNITS:
            unit = "יחידה"
        unit_price = _s(prices[index] if index < len(prices) else "")
        state["items"].append(
            {"title": title, "quantity": quantity, "unit": unit, "unit_price": unit_price}
        )
    if not state["items"]:
        state["items"] = [_blank_item()]

    parsed_items: list[dict] = []
    totals = None
    source_text = ""

    if state["input_mode"] == "items":
        if row_count > MAX_ITEMS:
            fail("items", f"ניתן להוסיף עד {MAX_ITEMS} פריטים להצעה אחת.")
        for index, row in enumerate(state["items"], start=1):
            title, price_raw = row["title"], row["unit_price"]
            if not title and not price_raw:
                continue
            prefix = f"פריט {index}"
            row_ok = True
            if len(title) < 2:
                fail(f"item_{index - 1}_title", f"{prefix}: יש להזין תיאור לפריט (לפחות 2 תווים).")
                row_ok = False
            elif len(title) > 160:
                fail(f"item_{index - 1}_title", f"{prefix}: התיאור ארוך מדי (עד 160 תווים).")
                row_ok = False
            try:
                qty = parse_quantity(row["quantity"])
            except ValueError:
                fail(f"item_{index - 1}_quantity", f"{prefix}: הכמות חייבת להיות מספר גדול מאפס.")
                qty = None
                row_ok = False
            try:
                unit_price = parse_money_to_agorot(price_raw)
            except ValueError:
                fail(f"item_{index - 1}_price", f"{prefix}: יש להזין מחיר תקין (מספר גדול או שווה לאפס).")
                unit_price = None
                row_ok = False
            if row_ok:
                parsed_items.append(
                    {
                        "position": len(parsed_items),
                        "title": title,
                        "description": "",
                        "quantity": qty,
                        "unit": row["unit"],
                        "unit_price_agorot": unit_price,
                    }
                )
        if not state["items"] or all(
            not row["title"] and not row["unit_price"] for row in state["items"]
        ):
            fail("items", "יש להוסיף לפחות פריט או שירות אחד להצעה.")
        elif not parsed_items and not any(e.startswith("פריט") for e in errors):
            fail("items", "יש להשלים לפחות פריט אחד עם תיאור ומחיר.")
        source_text = " ".join(item["title"] for item in parsed_items)
    else:
        if len(state["description"]) < 3:
            fail("description", "יש להזין תיאור קצר של השירות (לפחות 3 תווים).")
        elif len(state["description"]) > 300:
            fail("description", "התיאור ארוך מדי (עד 300 תווים).")

        free_price_agorot = None
        if state["free_price"]:
            try:
                free_price_agorot = parse_money_to_agorot(state["free_price"])
            except ValueError:
                fail("free_price", "יש להזין מחיר תקין לפני מע״מ.")
        else:
            free_price_agorot = extract_price_from_text(state["description"])
            if free_price_agorot is not None:
                state["free_price"] = agorot_to_input(free_price_agorot)
        if not state["free_price"] and "free_price" not in error_fields:
            fail("free_price", "יש להזין מחיר לפני מע״מ (אפשר גם לציין אותו בתוך התיאור).")
        elif free_price_agorot is not None and free_price_agorot <= 0:
            fail("free_price", "המחיר חייב להיות גדול מאפס.")
            free_price_agorot = None
        elif free_price_agorot is not None:
            parsed_items = [
                {
                    "position": 0,
                    "title": state["description"],
                    "description": "",
                    "quantity": Decimal("1"),
                    "unit": "פרויקט",
                    "unit_price_agorot": free_price_agorot,
                }
            ]
        source_text = state["description"]

    vat_bp = int(current_app.config["VAT_RATE_BP"])
    if parsed_items:
        totals = calc_totals(parsed_items, vat_bp)
        if state["input_mode"] == "items" and totals["subtotal_agorot"] <= 0:
            fail("items", "סך ההצעה לפני מע״מ חייב להיות גדול מאפס.")
        elif state["input_mode"] == "free" and totals["subtotal_agorot"] <= 0:
            fail("free_price", "המחיר חייב להיות גדול מאפס.")

    category = infer_category(source_text) if source_text.strip() else "other"
    if category not in CATEGORY_MAP:
        category = "other"

    amount_for_terms = totals["subtotal_agorot"] if totals else None
    if not state["payment_terms"]:
        state["payment_terms"] = draft_terms(source_text, amount_for_terms, category)["payment_terms"]
    if not state["warranty_terms"]:
        state["warranty_terms"] = draft_terms(source_text, amount_for_terms, category)["warranty_terms"]

    if not (10 <= len(state["payment_terms"]) <= 4000):
        fail("payment_terms", "תנאי התשלום צריכים להכיל בין 10 ל-4,000 תווים.")
    if not (10 <= len(state["warranty_terms"]) <= 4000):
        fail("warranty_terms", "תנאי האחריות צריכים להכיל בין 10 ל-4,000 תווים.")
    if len(state["notes"]) > 1000:
        fail("notes", "ההערות ללקוח ארוכות מדי (עד 1,000 תווים).")

    valid_until = (base_date + timedelta(days=validity_days)).isoformat()
    return {
        "state": state,
        "parsed_items": parsed_items,
        "totals": totals,
        "category": category,
        "category_label": category_label(category),
        "description": state["description"] if state["input_mode"] == "free" else "",
        "validity_days": validity_days,
        "valid_until": valid_until,
        "errors": errors,
        "error_fields": error_fields,
    }


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------
def _insert_items(db, quote_id: int, parsed_items: list[dict], line_totals: list[int]) -> None:
    for position, (item, line_total) in enumerate(zip(parsed_items, line_totals)):
        db.execute(
            """
            INSERT INTO quote_items
                (quote_id, position, title, description, quantity, unit, unit_price_agorot, line_total_agorot)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                quote_id,
                position,
                item["title"],
                item.get("description", ""),
                quantity_to_storage(item["quantity"]),
                item["unit"],
                int(item["unit_price_agorot"]),
                int(line_total),
            ),
        )


def _create_quote(result: dict) -> int:
    db = get_db()
    state = result["state"]
    totals = result["totals"]
    now = now_iso()
    today = israel_today()
    valid_until = (today + timedelta(days=result["validity_days"])).isoformat()
    share_token = secrets.token_urlsafe(24)
    quote_number = f"TMP-{secrets.token_hex(8)}"

    try:
        db.execute("BEGIN IMMEDIATE")
        fresh_user = db.execute("SELECT * FROM users WHERE id = ?", (g.user["id"],)).fetchone()
        left = quota_left(fresh_user, current_app.config["FREE_QUOTA"])
        if left is not None and left <= 0:
            db.rollback()
            return 0
        cur = db.execute(
            """
            INSERT INTO quotes (
                user_id, share_token, quote_number, input_mode, category,
                business_name, business_phone, business_email,
                client_name, client_phone, client_email, description,
                payment_terms, warranty_terms, notes, validity_days, valid_until, status,
                subtotal_agorot, vat_rate_bp, vat_agorot, total_agorot, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft', ?, ?, ?, ?, ?, ?)
            """,
            (
                g.user["id"], share_token, quote_number, state["input_mode"], result["category"],
                state["business_name"], state["business_phone"], state["business_email"],
                state["client_name"], state["client_phone"], state["client_email"], result["description"],
                state["payment_terms"], state["warranty_terms"], state["notes"],
                result["validity_days"], valid_until,
                totals["subtotal_agorot"], int(current_app.config["VAT_RATE_BP"]),
                totals["vat_agorot"], totals["total_agorot"], now, now,
            ),
        )
        quote_id = cur.lastrowid
        final_number = f"QC-{israel_now().year}-{quote_id:05d}"
        db.execute("UPDATE quotes SET quote_number = ? WHERE id = ?", (final_number, quote_id))
        _insert_items(db, quote_id, result["parsed_items"], totals["line_totals"])
        db.execute("UPDATE users SET quotes_used = quotes_used + 1 WHERE id = ?", (g.user["id"],))
        db.commit()
        return quote_id
    except Exception:
        db.rollback()
        raise


def _update_quote(quote_row, result: dict) -> None:
    db = get_db()
    state = result["state"]
    totals = result["totals"]
    valid_until = (_quote_base_date(quote_row) + timedelta(days=result["validity_days"])).isoformat()
    now = now_iso()
    try:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            """
            UPDATE quotes SET
                input_mode = ?, category = ?,
                business_name = ?, business_phone = ?, business_email = ?,
                client_name = ?, client_phone = ?, client_email = ?, description = ?,
                payment_terms = ?, warranty_terms = ?, notes = ?,
                validity_days = ?, valid_until = ?,
                subtotal_agorot = ?, vat_rate_bp = ?, vat_agorot = ?, total_agorot = ?,
                signature_data = NULL, signed_at = NULL, signed_by = NULL,
                status = 'draft', sent_at = NULL, updated_at = ?
            WHERE id = ? AND user_id = ?
            """,
            (
                state["input_mode"], result["category"],
                state["business_name"], state["business_phone"], state["business_email"],
                state["client_name"], state["client_phone"], state["client_email"], result["description"],
                state["payment_terms"], state["warranty_terms"], state["notes"],
                result["validity_days"], valid_until,
                totals["subtotal_agorot"], int(current_app.config["VAT_RATE_BP"]),
                totals["vat_agorot"], totals["total_agorot"], now,
                quote_row["id"], g.user["id"],
            ),
        )
        db.execute("DELETE FROM quote_items WHERE quote_id = ?", (quote_row["id"],))
        _insert_items(db, quote_row["id"], result["parsed_items"], totals["line_totals"])
        db.commit()
    except Exception:
        db.rollback()
        raise


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------
@bp.route("/quotes/new", methods=["GET", "POST"])
@login_required
@require_quote_creation_allowed
def new_quote():
    if request.method == "POST":
        result = parse_quote_submission(request.form, israel_today())
        if result["errors"]:
            return render_template(
                "quote_form.html",
                quote=None,
                state=result["state"],
                errors=result["errors"],
                error_fields=result["error_fields"],
                category_label=result["category_label"],
                category_key=result["category"],
                units=UNITS,
                welcome=request.args.get("welcome") == "1",
            ), 400
        quote_id = _create_quote(result)
        if quote_id == 0:
            flash("ההצעות החינמיות הסתיימו. שדרגו ל-Pro כדי ליצור הצעות נוספות.", "warning")
            return redirect(url_for("billing.upgrade", reason="limit"))
        flash("ההצעה נוצרה בהצלחה! אפשר לשלוח ללקוח, להדפיס או לחתום עליה.", "success")
        return redirect(url_for("quotes.quote_view", quote_id=quote_id, created=1))

    state = _default_state()
    return render_template(
        "quote_form.html",
        quote=None,
        state=state,
        errors=[],
        error_fields=set(),
        category_label=OTHER_LABEL,
        category_key="other",
        units=UNITS,
        welcome=request.args.get("welcome") == "1",
    )


@bp.route("/quotes/<int:quote_id>/edit", methods=["GET", "POST"])
@login_required
def edit_quote(quote_id: int):
    quote_row = _get_owned_quote(quote_id)
    items = _load_items(quote_id)
    base_date = _quote_base_date(quote_row)

    if request.method == "POST":
        result = parse_quote_submission(request.form, base_date)
        if result["errors"]:
            return render_template(
                "quote_form.html",
                quote=quote_row,
                state=result["state"],
                errors=result["errors"],
                error_fields=result["error_fields"],
                category_label=result["category_label"],
                category_key=result["category"],
                units=UNITS,
                welcome=False,
            ), 400
        had_signature = bool(quote_row["signature_data"])
        _update_quote(quote_row, result)
        if had_signature:
            flash("ההצעה עודכנה בהצלחה. החתימה הקודמת אופסה ויש לחתום מחדש.", "success")
        else:
            flash("ההצעה עודכנה בהצלחה.", "success")
        return redirect(url_for("quotes.quote_view", quote_id=quote_id))

    state = _state_from_quote(quote_row, items)
    return render_template(
        "quote_form.html",
        quote=quote_row,
        state=state,
        errors=[],
        error_fields=set(),
        category_label=category_label(quote_row["category"]),
        category_key=quote_row["category"],
        units=UNITS,
        welcome=False,
    )


@bp.get("/quotes/<int:quote_id>")
@login_required
def quote_view(quote_id: int):
    quote_row = _get_owned_quote(quote_id)
    items = _load_items(quote_id)
    public_url = _public_url(quote_row)
    whatsapp_url = build_whatsapp_url(quote_row, public_url)
    return render_template(
        "quote_view.html",
        quote=quote_row,
        items=items,
        public_url=public_url,
        whatsapp_url=whatsapp_url,
        just_created=request.args.get("created") == "1",
    )


@bp.get("/quotes/<int:quote_id>/print")
@login_required
def print_quote(quote_id: int):
    quote_row = _get_owned_quote(quote_id)
    items = _load_items(quote_id)
    return render_template(
        "print.html",
        quote=quote_row,
        items=items,
        vat_rate_bp=quote_row["vat_rate_bp"],
        auto_print=True,
    )


@bp.post("/quotes/<int:quote_id>/delete")
@login_required
def delete_quote(quote_id: int):
    _get_owned_quote(quote_id)
    db = get_db()
    db.execute("DELETE FROM quotes WHERE id = ? AND user_id = ?", (quote_id, g.user["id"]))
    db.commit()
    flash("ההצעה נמחקה. מכסת ההצעות החינמיות לא משתנה בעקבות מחיקה.", "info")
    return redirect(url_for("main.dashboard"))


# ---------------------------------------------------------------------------
# JSON APIs
# ---------------------------------------------------------------------------
def _draft_amount_from_request(data: dict, mode: str, description: str):
    if mode == "free":
        raw_price = data.get("price")
        if raw_price not in (None, ""):
            try:
                return parse_money_to_agorot(raw_price)
            except ValueError:
                pass
        return extract_price_from_text(description)

    items = []
    if isinstance(data.get("items"), list):
        for item in data["items"][:MAX_ITEMS]:
            if not isinstance(item, dict):
                continue
            title = _s(item.get("title", ""))[:160]
            raw_price = item.get("price")
            if raw_price in (None, ""):
                continue
            try:
                quantity = parse_quantity(item.get("quantity", 1) or 1)
                price = parse_money_to_agorot(raw_price)
            except ValueError:
                continue
            items.append({"quantity": quantity, "unit_price_agorot": price})
    if not items:
        return None
    return calc_totals(items, int(current_app.config["VAT_RATE_BP"]))["subtotal_agorot"]


@bp.post("/api/draft")
@login_required
def api_draft():
    data = request.get_json(silent=True) or {}
    mode = data.get("mode") if data.get("mode") in {"items", "free"} else "free"

    if mode == "free":
        description = _s(data.get("description", ""))[:300]
        parts = [description] if description else []
    else:
        parts = []
        raw_items = data.get("items") if isinstance(data.get("items"), list) else []
        for item in raw_items[:MAX_ITEMS]:
            if not isinstance(item, dict):
                continue
            title = _s(item.get("title", ""))[:160]
            if title:
                parts.append(title)
        description = ""

    text = " ".join(parts).strip()
    if not text:
        return jsonify(
            category="other",
            category_label=OTHER_LABEL,
            payment_terms="",
            warranty_terms="",
            amount_agorot=None,
        )

    amount = _draft_amount_from_request(data, mode, description)
    drafted = draft_terms(text, amount)
    drafted["amount_agorot"] = amount
    return jsonify(drafted)


@bp.post("/api/quotes/<int:quote_id>/signature")
@login_required
def api_sign_quote(quote_id: int):
    quote_row = _get_owned_quote(quote_id)
    data = request.get_json(silent=True) or {}
    if quote_row["signature_data"]:
        return jsonify(error="ההצעה כבר נחתמה."), 409
    signature, error = validate_signature_data(data.get("signature"))
    if error:
        return jsonify(error=error), 400

    signed_by = _s(data.get("signed_by") or quote_row["client_name"])
    if not 2 <= len(signed_by) <= 80:
        return jsonify(error="יש להזין את שם החותם (2 עד 80 תווים)."), 400

    now = now_iso()
    db = get_db()
    cur = db.execute(
        """
        UPDATE quotes
        SET signature_data = ?, signed_at = ?, signed_by = ?, status = 'signed', updated_at = ?
        WHERE id = ? AND user_id = ? AND signature_data IS NULL
        """,
        (signature, now, signed_by, now, quote_id, g.user["id"]),
    )
    db.commit()
    if cur.rowcount == 0:
        return jsonify(error="ההצעה כבר נחתמה."), 409
    return jsonify(
        ok=True,
        signed_at=format_datetime_he(now),
        signed_by=signed_by,
        status="signed",
    )


@bp.post("/api/quotes/<int:quote_id>/sent")
@login_required
def api_mark_sent(quote_id: int):
    _get_owned_quote(quote_id)
    now = now_iso()
    db = get_db()
    db.execute(
        """
        UPDATE quotes
        SET status = CASE WHEN status = 'draft' THEN 'sent' ELSE status END,
            sent_at = COALESCE(sent_at, ?),
            updated_at = ?
        WHERE id = ? AND user_id = ?
        """,
        (now, now, quote_id, g.user["id"]),
    )
    db.commit()
    row = db.execute("SELECT status FROM quotes WHERE id = ?", (quote_id,)).fetchone()
    return jsonify(ok=True, status=row["status"])
