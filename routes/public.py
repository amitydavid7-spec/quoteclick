"""Public read-and-sign view of a quote, addressed by an unguessable token."""
from __future__ import annotations

from flask import Blueprint, abort, current_app, jsonify, render_template, request, url_for

from db import get_db
from helpers import format_datetime_he, now_iso
from signatures import validate_signature_data

bp = Blueprint("public", __name__)


def _s(value) -> str:
    return " ".join(str(value or "").replace("\xa0", " ").split())


def _find_quote(token: str):
    if not token or len(token) < 16 or len(token) > 80:
        abort(404)
    row = get_db().execute("SELECT * FROM quotes WHERE share_token = ?", (token,)).fetchone()
    if row is None:
        abort(404)
    return row


def _public_url(token: str) -> str:
    base = current_app.config.get("PUBLIC_BASE_URL", "").rstrip("/")
    path = url_for("public.public_quote", token=token)
    return f"{base}{path}" if base else url_for("public.public_quote", token=token, _external=True)


@bp.get("/q/<token>")
def public_quote(token: str):
    quote_row = _find_quote(token)
    items = get_db().execute(
        "SELECT * FROM quote_items WHERE quote_id = ? ORDER BY position, id", (quote_row["id"],)
    ).fetchall()
    return render_template(
        "public_quote.html",
        quote=quote_row,
        items=items,
        share_url=_public_url(token),
        just_signed=request.args.get("signed") == "1",
    )


@bp.post("/api/public/quotes/<token>/signature")
def public_sign(token: str):
    quote_row = _find_quote(token)
    if quote_row["signature_data"]:
        return jsonify(error="ההצעה הזו כבר נחתמה דיגיטלית."), 409

    data = request.get_json(silent=True) or {}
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
        WHERE id = ? AND signature_data IS NULL
        """,
        (signature, now, signed_by, now, quote_row["id"]),
    )
    db.commit()
    if cur.rowcount == 0:
        return jsonify(error="ההצעה הזו כבר נחתמה דיגיטלית."), 409
    return jsonify(
        ok=True,
        signed_at=format_datetime_he(now),
        signed_by=signed_by,
        status="signed",
    )
