"""Verified Paddle Billing webhook and checkout settings."""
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
