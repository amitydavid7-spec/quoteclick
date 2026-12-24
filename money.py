"""Money, VAT and quantity helpers.

All monetary values are stored as integer agorot (1 ILS = 100 agorot)
so VAT calculations never suffer from floating point drift.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

AGOROT = Decimal("1")


def parse_money_to_agorot(value) -> int:
    """Parse a user-entered amount ("1,250.50", "₪ 300", 99.9) into agorot."""
    if value is None:
        raise ValueError("missing amount")
    if isinstance(value, bool):
        raise ValueError("invalid amount")
    if isinstance(value, int):
        return value * 100
    if isinstance(value, float):
        raw = str(value)
    else:
        raw = str(value)

    cleaned = (
        raw.strip()
        .replace("₪", "")
        .replace("ש״ח", "")
        .replace('ש"ח', "")
        .replace("שח", "")
        .replace("שקל", "")
        .replace("שקלים", "")
        .replace("\u00a0", "")
        .replace(" ", "")
    )
    if not cleaned:
        raise ValueError("missing amount")
    # In Israeli input commas are normally thousands separators.
    cleaned = cleaned.replace(",", "")
    try:
        amount = Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError("invalid amount") from exc
    if not amount.is_finite() or amount < 0:
        raise ValueError("invalid amount")
    if amount > Decimal("100000000"):
        raise ValueError("amount too large")
    return int((amount * 100).quantize(AGOROT, rounding=ROUND_HALF_UP))


def agorot_to_input(agorot: int) -> str:
    """Return a plain editable amount such as 1250.50."""
    return f"{int(agorot) / 100:.2f}"


def format_money(agorot: int) -> str:
    """Format agorot as '₪1,250.50'."""
    value = Decimal(int(agorot)) / 100
    sign = "-" if value < 0 else ""
    value = abs(value)
    return f"{sign}₪{value:,.2f}"


def format_money_short(agorot: int) -> str:
    """Format large dashboard values without redundant agorot."""
    value = Decimal(int(agorot)) / 100
    if value == value.to_integral_value():
        return f"₪{int(value):,}"
    return f"₪{value:,.2f}"


def parse_quantity(value) -> Decimal:
    """Validate and normalize a line-item quantity."""
    if value is None or isinstance(value, bool):
        raise ValueError("invalid quantity")
    raw = str(value).strip().replace(",", ".")
    if not raw:
        raise ValueError("missing quantity")
    try:
        qty = Decimal(raw)
    except InvalidOperation as exc:
        raise ValueError("invalid quantity") from exc
    if not qty.is_finite() or qty <= 0 or qty > Decimal("100000"):
        raise ValueError("invalid quantity")
    return qty.normalize()


def quantity_to_storage(qty: Decimal) -> str:
    """Canonical string stored in SQLite (avoids scientific notation)."""
    normalized = qty.normalize()
    text = format(normalized, "f")
    return text or "0"


def format_quantity(value) -> str:
    qty = parse_quantity(value)
    text = format(qty, "f")
    return text


def calc_line_total(quantity: Decimal, unit_price_agorot: int) -> int:
    amount = Decimal(str(quantity)) * Decimal(int(unit_price_agorot))
    return int(amount.quantize(AGOROT, rounding=ROUND_HALF_UP))


def calc_totals(items, vat_rate_bp: int = 1800) -> dict:
    """Calculate line totals, subtotal, VAT and grand total.

    `items` is an iterable of dicts with `quantity` (Decimal/str) and
    `unit_price_agorot` (int). Line totals are rounded to the nearest agora.
    """
    line_totals = []
    for item in items:
        qty = item["quantity"]
        if not isinstance(qty, Decimal):
            qty = parse_quantity(qty)
        line_totals.append(calc_line_total(qty, int(item["unit_price_agorot"])))
    subtotal = sum(line_totals)
    vat = int(
        (Decimal(subtotal) * Decimal(int(vat_rate_bp)) / Decimal(10000)).quantize(
            AGOROT, rounding=ROUND_HALF_UP
        )
    )
    return {
        "line_totals": line_totals,
        "subtotal_agorot": subtotal,
        "vat_agorot": vat,
        "total_agorot": subtotal + vat,
    }


def vat_label(vat_rate_bp: int) -> str:
    percent = Decimal(int(vat_rate_bp)) / 100
    text = format(percent.normalize(), "f")
    return f"{text}%"
