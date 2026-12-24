"""SQLite connection handling and Flask CLI commands."""
from __future__ import annotations

import secrets
import sqlite3
from datetime import timedelta
from pathlib import Path

import click
from flask import current_app, g
from flask.cli import with_appcontext

from helpers import now_iso, utcnow


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        db_path = Path(current_app.config["DATABASE"])
        db_path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(str(db_path), timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("PRAGMA busy_timeout = 5000")
        g.db = db
    return g.db


def close_db(exception=None) -> None:
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db(seed: bool = True) -> None:
    db = get_db()
    with current_app.open_resource("schema.sql") as schema_file:
        db.executescript(schema_file.read().decode("utf-8"))
    try:
        db.execute("PRAGMA journal_mode = WAL")
    except sqlite3.DatabaseError:
        pass
    db.commit()
    if seed and current_app.config.get("SEED_DEMO_COUPON"):
        seed_demo_coupon()


def seed_demo_coupon() -> None:
    """Create the local demo coupon once. Production keeps SEED_DEMO_COUPON=0."""
    code = str(current_app.config.get("DEMO_COUPON_CODE", "")).strip().upper()
    days = int(current_app.config.get("DEMO_COUPON_DAYS", 30))
    if not code or days <= 0:
        return
    db = get_db()
    db.execute(
        """
        INSERT OR IGNORE INTO coupons (code, days, max_uses, active, note, created_at)
        VALUES (?, ?, 1000, 1, 'קופון הדגמה מקומי', ?)
        """,
        (code, days, now_iso()),
    )
    db.commit()


def _generate_coupon_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    part = lambda: "".join(secrets.choice(alphabet) for _ in range(4))
    return f"PRO-{part()}-{part()}"


@click.command("init-db")
@with_appcontext
def init_db_command() -> None:
    """Create database tables and the optional local demo coupon."""
    init_db(seed=True)
    click.echo("מסד הנתונים אותחל בהצלחה.")


@click.command("create-coupon")
@click.option("--days", default=30, show_default=True, type=int, help="ימי Pro שיתקבלו במימוש הקוד")
@click.option("--max-uses", default=1, show_default=True, type=int, help="מספר המימושים המרבי")
@click.option("--code", default=None, help="קוד מותאם אישית (ברירת מחדל: Generated)")
@click.option("--expires-days", default=None, type=int, help="תוקף הקוד בימים (אופציונלי)")
@click.option("--note", default="", help="הערה פנימית")
@with_appcontext
def create_coupon_command(days: int, max_uses: int, code: str | None, expires_days: int | None, note: str) -> None:
    """Create a coupon that unlocks Pro for a number of days."""
    if days <= 0 or max_uses <= 0:
        raise click.ClickException("days and max-uses must be positive")
    coupon_code = (code or _generate_coupon_code()).strip().upper()
    expires_at = None
    if expires_days is not None:
        expires_at = (utcnow() + timedelta(days=expires_days)).isoformat(timespec="seconds")
    db = get_db()
    try:
        db.execute(
            """
            INSERT INTO coupons (code, days, max_uses, active, expires_at, note, created_at)
            VALUES (?, ?, ?, 1, ?, ?, ?)
            """,
            (coupon_code, days, max_uses, expires_at, note.strip(), now_iso()),
        )
        db.commit()
    except sqlite3.IntegrityError as exc:
        raise click.ClickException(f"Coupon code already exists: {coupon_code}") from exc
    click.echo(f"נוצר קופון: {coupon_code} | {days} ימי Pro | עד {max_uses} מימושים")


@click.command("list-coupons")
@with_appcontext
def list_coupons_command() -> None:
    """List all coupons and their usage."""
    rows = get_db().execute("SELECT * FROM coupons ORDER BY id DESC").fetchall()
    if not rows:
        click.echo("אין קופונים במערכת.")
        return
    for row in rows:
        status = "פעיל" if row["active"] else "מושבת"
        expires = row["expires_at"] or "ללא תפוגה"
        click.echo(
            f"{row['code']} | {row['days']} ימים | {row['used_count']}/{row['max_uses']} | "
            f"{status} | תפוגה: {expires} | {row['note']}"
        )


def init_app(app) -> None:
    app.teardown_appcontext(close_db)
    app.cli.add_command(init_db_command)
    app.cli.add_command(create_coupon_command)
    app.cli.add_command(list_coupons_command)
