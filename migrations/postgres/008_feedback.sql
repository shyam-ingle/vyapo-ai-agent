-- Postgres version of ../008_feedback.sql
CREATE TABLE lead_status_history (
    history_id  BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    biz_id      TEXT NOT NULL,
    lead_id     INTEGER NOT NULL,
    from_status TEXT NOT NULL,
    to_status   TEXT NOT NULL,
    changed_by  TEXT NOT NULL,     -- 'agent', or 'human:<username>'
    created_at  TEXT NOT NULL,
    FOREIGN KEY (biz_id, lead_id) REFERENCES leads(biz_id, lead_id)
);
CREATE INDEX idx_status_history ON lead_status_history(biz_id, created_at);

-- Agent replies the super admin marked as wrong, for the biweekly review. One flag per reply.
CREATE TABLE reply_flags (
    biz_id          TEXT NOT NULL,
    message_id      INTEGER NOT NULL,
    conversation_id INTEGER NOT NULL,
    category        TEXT NOT NULL CHECK (category IN ('facts', 'tone', 'other')),
    note            TEXT NOT NULL DEFAULT '',
    flagged_by      TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'fixed', 'rejected')),
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    PRIMARY KEY (biz_id, message_id),
    FOREIGN KEY (biz_id, conversation_id) REFERENCES conversations(biz_id, conversation_id)
);
ALTER TABLE lead_status_history ENABLE ROW LEVEL SECURITY;
ALTER TABLE reply_flags ENABLE ROW LEVEL SECURITY;
