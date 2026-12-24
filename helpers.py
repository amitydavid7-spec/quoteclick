"""Small shared helpers: time, dates, plans and phone numbers."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

try:
    ISRAEL_TZ = ZoneInfo("Asia/Jerusalem")
except Exception:  # pragma: no cover - fallback if tzdata is unavailable
    ISRAEL_TZ = timezone(timedelta(hours=2))


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def now_iso() -> str:
    return utcnow().isoformat(timespec="seconds")


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def israel_now() -> datetime:
    return utcnow().astimezone(ISRAEL_TZ)


def israel_today() -> date:
    return israel_now().date()


def add_days_iso(base_iso: str | None, days: int) -> str:
    base = parse_iso(base_iso) or utcnow()
    return (base + timedelta(days=int(days))).isoformat(timespec="seconds")


def format_date(value) -> str:
    """Format a date / ISO string as DD/MM/YYYY."""
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.astimezone(ISRAEL_TZ).strftime("%d/%m/%Y")
    if isinstance(value, date):
        return value.strftime("%d/%m/%Y")
    text = str(value)
    try:
        if "T" in text:
            return parse_iso(text).astimezone(ISRAEL_TZ).strftime("%d/%m/%Y")
        return datetime.strptime(text[:10], "%Y-%m-%d").strftime("%d/%m/%Y")
    except (ValueError, AttributeError):
        return text


def format_datetime_he(value) -> str:
    """Format a timestamp as DD/MM/YYYY HH:MM in Israel time."""
    parsed = parse_iso(str(value)) if value else None
    if not parsed:
        return ""
    return parsed.astimezone(ISRAEL_TZ).strftime("%d/%m/%Y בשעה %H:%M")


def format_date_he_words(value: date) -> str:
    """Format a date in Hebrew friendly form, e.g. 24 בדצמבר 2026."""
    months = [
        "בינואר", "בפברואר", "במרץ", "באפריל", "במאי", "ביוני",
        "ביולי", "באוגוסט", "בספטמבר", "באוקטובר", "בנובמבר", "בדצמבר",
    ]
    return f"{value.day} {months[value.month - 1]} {value.year}"


def is_pro(user) -> bool:
    """Return True when the user has an active Pro subscription."""
    if not user:
        return False
    try:
        plan = user["plan"]
        pro_until = user["pro_until"]
    except (KeyError, IndexError, TypeError):
        return False
    if plan != "pro":
        return False
    until = parse_iso(pro_until)
    return until is None or until > utcnow()


def quota_left(user, free_quota: int) -> int | None:
    """Remaining free quotes, or None for active Pro users."""
    if is_pro(user):
        return None
    used = int(user["quotes_used"]) if user else 0
    return max(0, int(free_quota) - used)


def normalize_israeli_phone(raw: str | None) -> str:
    """Normalize an Israeli phone number to international digits for wa.me."""
    if not raw:
        return ""
    digits = "".join(ch for ch in str(raw) if ch.isdigit())
    if digits.startswith("00"):
        digits = digits[2:]
    if digits.startswith("972"):
        candidate = digits
    elif digits.startswith("0"):
        candidate = "972" + digits[1:]
    elif len(digits) == 9 and digits.startswith("5"):
        candidate = "972" + digits
    else:
        candidate = digits
    if 10 <= len(candidate) <= 15 and candidate.startswith("972"):
        return candidate
    return ""


def safe_next_url(target: str | None, fallback: str = "dashboard") -> str:
    """Only allow local absolute paths to prevent open redirects."""
    from flask import url_for

    if not target or not isinstance(target, str):
        return url_for(fallback)
    target = target.strip()
    if not target.startswith("/") or target.startswith("//") or "\\" in target:
        return url_for(fallback)
    return target
