-- Postgres version of ../001_init.sql. Keep the two in step.
-- Every business table carries biz_id (same pattern as hotel_id in BKAI Vanika).
-- Composite foreign keys (biz_id, id) make a row unable to point at another business's row.

CREATE TABLE businesses (
    biz_id           TEXT PRIMARY KEY,
    name             TEXT NOT NULL,
    pack_id          TEXT NOT NULL,
    phone_number_id  TEXT NOT NULL UNIQUE,
    status           TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'disabled')),
    created_at       TEXT NOT NULL
);

CREATE TABLE business_configs (
    biz_id      TEXT NOT NULL REFERENCES businesses(biz_id),
    version     INTEGER NOT NULL,
    config_json TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    PRIMARY KEY (biz_id, version)
);

-- super_admin has no biz_id and can reach every business; other roles belong to one.
CREATE TABLE users (
    user_id       BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    biz_id        TEXT REFERENCES businesses(biz_id),
    username      TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL CHECK (role IN ('super_admin', 'admin', 'sales')),
    created_at    TEXT NOT NULL,
    CHECK ((role = 'super_admin' AND biz_id IS NULL) OR (role <> 'super_admin' AND biz_id IS NOT NULL))
);

CREATE TABLE contacts (
    contact_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    biz_id     TEXT NOT NULL REFERENCES businesses(biz_id),
    phone      TEXT NOT NULL,
    name       TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE (biz_id, phone),
    UNIQUE (biz_id, contact_id)
);

CREATE TABLE conversations (
    conversation_id      BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    biz_id               TEXT NOT NULL,
    contact_id           BIGINT NOT NULL,
    channel              TEXT NOT NULL DEFAULT 'whatsapp',
    last_user_message_at TEXT,
    created_at           TEXT NOT NULL,
    UNIQUE (biz_id, contact_id),
    UNIQUE (biz_id, conversation_id),
    FOREIGN KEY (biz_id, contact_id) REFERENCES contacts(biz_id, contact_id)
);

CREATE TABLE messages (
    message_id      BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    biz_id          TEXT NOT NULL,
    conversation_id BIGINT NOT NULL,
    direction       TEXT NOT NULL CHECK (direction IN ('in', 'out')),
    wa_message_id   TEXT,
    msg_type        TEXT NOT NULL DEFAULT 'text',
    text            TEXT NOT NULL DEFAULT '',
    raw_json        TEXT NOT NULL DEFAULT '{}',
    created_at      TEXT NOT NULL,
    UNIQUE (biz_id, wa_message_id),
    FOREIGN KEY (biz_id, conversation_id) REFERENCES conversations(biz_id, conversation_id)
);
CREATE INDEX idx_messages_conv ON messages(biz_id, conversation_id, message_id);

CREATE TABLE leads (
    lead_id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    biz_id           TEXT NOT NULL,
    contact_id       BIGINT NOT NULL,
    conversation_id  BIGINT NOT NULL,
    ctwa_clid        TEXT NOT NULL DEFAULT '',
    ad_id            TEXT NOT NULL DEFAULT '',
    source_type      TEXT NOT NULL DEFAULT '',
    first_message_at TEXT NOT NULL,
    answers_json     TEXT NOT NULL DEFAULT '{}',
    result           TEXT NOT NULL DEFAULT 'in_progress' CHECK (result IN ('in_progress', 'qualified', 'junk')),
    owner            TEXT NOT NULL DEFAULT '',
    bot_paused       INTEGER NOT NULL DEFAULT 0,
    remark           TEXT NOT NULL DEFAULT '',
    outcome          TEXT NOT NULL DEFAULT '',
    version          INTEGER NOT NULL DEFAULT 1,
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL,
    UNIQUE (biz_id, contact_id),
    UNIQUE (biz_id, lead_id),
    FOREIGN KEY (biz_id, contact_id) REFERENCES contacts(biz_id, contact_id),
    FOREIGN KEY (biz_id, conversation_id) REFERENCES conversations(biz_id, conversation_id)
);
CREATE INDEX idx_leads_result ON leads(biz_id, result, updated_at);

CREATE TABLE turn_traces (
    trace_id        BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    biz_id          TEXT NOT NULL REFERENCES businesses(biz_id),
    conversation_id BIGINT,
    wa_message_id   TEXT,
    config_version  INTEGER,
    code_version    TEXT NOT NULL,
    status          TEXT NOT NULL,  -- received | stored | duplicate | error
    error           TEXT NOT NULL DEFAULT '',
    inbound_json    TEXT NOT NULL DEFAULT '{}',
    timings_json    TEXT NOT NULL DEFAULT '{}',
    created_at      TEXT NOT NULL,
    FOREIGN KEY (biz_id, conversation_id) REFERENCES conversations(biz_id, conversation_id)
);
CREATE INDEX idx_traces_conv ON turn_traces(biz_id, conversation_id, trace_id);

-- Raw webhook payloads for debugging. biz_id is empty when the number is unknown.
CREATE TABLE webhook_audit (
    audit_id        BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    biz_id          TEXT,
    phone_number_id TEXT NOT NULL DEFAULT '',
    result          TEXT NOT NULL,
    reason          TEXT NOT NULL DEFAULT '',
    payload_json    TEXT NOT NULL,
    created_at      TEXT NOT NULL
);

-- Deny by default to Supabase's API roles. The backend connects as the table owner, which is not affected.
ALTER TABLE businesses ENABLE ROW LEVEL SECURITY;
ALTER TABLE business_configs ENABLE ROW LEVEL SECURITY;
ALTER TABLE users ENABLE ROW LEVEL SECURITY;
ALTER TABLE contacts ENABLE ROW LEVEL SECURITY;
ALTER TABLE conversations ENABLE ROW LEVEL SECURITY;
ALTER TABLE messages ENABLE ROW LEVEL SECURITY;
ALTER TABLE leads ENABLE ROW LEVEL SECURITY;
ALTER TABLE turn_traces ENABLE ROW LEVEL SECURITY;
ALTER TABLE webhook_audit ENABLE ROW LEVEL SECURITY;
