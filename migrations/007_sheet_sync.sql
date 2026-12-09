-- Leads owed to a business's Google Sheet. One row per lead; the sheet row is found by lead id, so sorting the sheet is safe.
CREATE TABLE sheet_sync (
    biz_id          TEXT NOT NULL,
    lead_id         INTEGER NOT NULL,
    status          TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'synced', 'failed')),
    content_hash    TEXT NOT NULL DEFAULT '',     -- of the row last queued; a change queues the lead again
    attempts        INTEGER NOT NULL DEFAULT 0,
    last_attempt_at INTEGER NOT NULL DEFAULT 0,
    error           TEXT NOT NULL DEFAULT '',
    updated_at      TEXT NOT NULL,
    PRIMARY KEY (biz_id, lead_id),
    FOREIGN KEY (biz_id, lead_id) REFERENCES leads(biz_id, lead_id)
);
