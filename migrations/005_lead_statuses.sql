-- Two more lead statuses: interested and confirmed. Table rebuild, as in 002.
PRAGMA foreign_keys = OFF;
BEGIN;
CREATE TABLE leads_new (
    lead_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    biz_id           TEXT NOT NULL,
    contact_id       INTEGER NOT NULL,
    conversation_id  INTEGER NOT NULL,
    ctwa_clid        TEXT NOT NULL DEFAULT '',
    ad_id            TEXT NOT NULL DEFAULT '',
    source_type      TEXT NOT NULL DEFAULT '',
    first_message_at TEXT NOT NULL,
    answers_json     TEXT NOT NULL DEFAULT '{}',
    result           TEXT NOT NULL DEFAULT 'in_progress' CHECK (result IN ('in_progress', 'interested', 'qualified', 'confirmed', 'junk')),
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
INSERT INTO leads_new (lead_id, biz_id, contact_id, conversation_id, ctwa_clid, ad_id, source_type, first_message_at, answers_json, result, owner, bot_paused, remark, outcome, version, created_at, updated_at)
    SELECT lead_id, biz_id, contact_id, conversation_id, ctwa_clid, ad_id, source_type, first_message_at, answers_json, result, owner, bot_paused, remark, outcome, version, created_at, updated_at FROM leads;
DROP TABLE leads;
ALTER TABLE leads_new RENAME TO leads;
CREATE INDEX idx_leads_result ON leads(biz_id, result, updated_at);
-- "qualified" used to mean any intent. Those leads are now "interested", unless they met the requirements and agreed to a call.
UPDATE leads SET result = 'interested' WHERE result = 'qualified'
    AND NOT (answers_json LIKE '%"agrees_to_call": true%' AND answers_json LIKE '%meets the must-haves%');
COMMIT;
PRAGMA foreign_keys = ON;
