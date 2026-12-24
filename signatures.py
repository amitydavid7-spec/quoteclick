"""Validation for canvas signatures sent from the browser."""
from __future__ import annotations

import base64
import binascii
import re

DATA_URL_RE = re.compile(r"^data:image/png;base64,([A-Za-z0-9+/=\s]+)$")
MAX_SIGNATURE_CHARS = 1_500_000
MAX_SIGNATURE_BYTES = 1_100_000
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def validate_signature_data(data_url) -> tuple[str | None, str | None]:
    """Return (clean_data_url, error_message)."""
    if not isinstance(data_url, str) or not data_url:
        return None, "לא התקבלה חתימה. נסו לצייר את החתימה שוב."
    if len(data_url) > MAX_SIGNATURE_CHARS:
        return None, "החתימה גדולה מדי. נסו לצייר אותה מחדש."
    match = DATA_URL_RE.match(data_url.strip())
    if not match:
        return None, "קובץ החתימה אינו תקין."
    payload = re.sub(r"\s+", "", match.group(1))
    try:
        raw = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError):
        return None, "קובץ החתימה אינו תקין."
    if len(raw) < 100 or len(raw) > MAX_SIGNATURE_BYTES or not raw.startswith(PNG_MAGIC):
        return None, "קובץ החתימה אינו תקין."
    return f"data:image/png;base64,{payload}", None
