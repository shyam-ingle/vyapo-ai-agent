-- Contacts are identified by business + channel + sender ID.
--   whatsapp: external_id is the WhatsApp number (digits)
--   web:      external_id is a hash of the visitor's browser token; phone stays empty until the visitor gives one
-- `phone` is the real number sales can call (same as external_id for WhatsApp).
-- Table rebuild as SQLite documents it (foreign keys off while swapping).
PRAGMA foreign_keys = OFF;
BEGIN;
CREATE TABLE contacts_new (
    contact_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    biz_id      TEXT NOT NULL REFERENCES businesses(biz_id),
    channel     TEXT NOT NULL DEFAULT 'whatsapp' CHECK (channel IN ('whatsapp', 'web')),
    external_id TEXT NOT NULL,
    phone       TEXT NOT NULL DEFAULT '',
    name        TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL,
    UNIQUE (biz_id, channel, external_id),
    UNIQUE (biz_id, contact_id)
);
INSERT INTO contacts_new (contact_id, biz_id, channel, external_id, phone, name, created_at)
    SELECT contact_id, biz_id, 'whatsapp', phone, phone, name, created_at FROM contacts;
DROP TABLE contacts;
ALTER TABLE contacts_new RENAME TO contacts;
COMMIT;
PRAGMA foreign_keys = ON;
