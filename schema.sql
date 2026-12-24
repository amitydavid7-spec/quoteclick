PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    email         TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT    NOT NULL,
    full_name     TEXT    NOT NULL DEFAULT '',
    plan          TEXT    NOT NULL DEFAULT 'free' CHECK (plan IN ('free', 'pro')),
    pro_until     TEXT,
    quotes_used   INTEGER NOT NULL DEFAULT 0 CHECK (quotes_used >= 0),
    created_at    TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS quotes (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id           INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    share_token       TEXT    NOT NULL UNIQUE,
    quote_number      TEXT    NOT NULL,
    input_mode        TEXT    NOT NULL CHECK (input_mode IN ('items', 'free')),
    category          TEXT    NOT NULL DEFAULT 'other',
    business_name     TEXT    NOT NULL,
    business_phone    TEXT    NOT NULL,
    business_email    TEXT    NOT NULL DEFAULT '',
    client_name       TEXT    NOT NULL,
    client_phone      TEXT    NOT NULL DEFAULT '',
    client_email      TEXT    NOT NULL DEFAULT '',
    description       TEXT    NOT NULL DEFAULT '',
    payment_terms     TEXT    NOT NULL,
    warranty_terms    TEXT    NOT NULL,
    notes             TEXT    NOT NULL DEFAULT '',
    validity_days     INTEGER NOT NULL DEFAULT 30 CHECK (validity_days BETWEEN 1 AND 365),
    valid_until       TEXT    NOT NULL,
    status            TEXT    NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'sent', 'signed')),
    subtotal_agorot   INTEGER NOT NULL CHECK (subtotal_agorot >= 0),
    vat_rate_bp       INTEGER NOT NULL DEFAULT 1800,
    vat_agorot        INTEGER NOT NULL CHECK (vat_agorot >= 0),
    total_agorot      INTEGER NOT NULL CHECK (total_agorot >= 0),
    signature_data    TEXT,
    signed_at         TEXT,
    signed_by         TEXT,
    sent_at           TEXT,
    created_at        TEXT    NOT NULL,
    updated_at        TEXT    NOT NULL,
    UNIQUE(user_id, quote_number)
);

CREATE INDEX IF NOT EXISTS idx_quotes_user_created ON quotes(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_quotes_share_token ON quotes(share_token);

CREATE TABLE IF NOT EXISTS quote_items (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    quote_id           INTEGER NOT NULL REFERENCES quotes(id) ON DELETE CASCADE,
    position           INTEGER NOT NULL DEFAULT 0,
    title              TEXT    NOT NULL,
    description        TEXT    NOT NULL DEFAULT '',
    quantity           TEXT    NOT NULL DEFAULT '1',
    unit               TEXT    NOT NULL DEFAULT 'יחידה',
    unit_price_agorot  INTEGER NOT NULL CHECK (unit_price_agorot >= 0),
    line_total_agorot  INTEGER NOT NULL CHECK (line_total_agorot >= 0)
);

CREATE INDEX IF NOT EXISTS idx_quote_items_quote ON quote_items(quote_id, position);

CREATE TABLE IF NOT EXISTS coupons (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    code        TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    days        INTEGER NOT NULL CHECK (days > 0),
    max_uses    INTEGER NOT NULL DEFAULT 1 CHECK (max_uses > 0),
    used_count  INTEGER NOT NULL DEFAULT 0,
    active      INTEGER NOT NULL DEFAULT 1,
    expires_at  TEXT,
    note        TEXT    NOT NULL DEFAULT '',
    created_at  TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS coupon_redemptions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    coupon_id   INTEGER NOT NULL REFERENCES coupons(id) ON DELETE CASCADE,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    redeemed_at TEXT    NOT NULL,
    UNIQUE (coupon_id, user_id)
);
