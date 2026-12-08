-- Lead results owed to Meta's Conversions API. One row per lead and event: Meta does not remove duplicates.
CREATE TABLE capi_events (
    biz_id          TEXT NOT NULL,
    lead_id         INTEGER NOT NULL,
    event_name      TEXT NOT NULL,
    event_time      INTEGER NOT NULL,
    value           REAL,            -- amount, for a Purchase only
    status          TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'sent', 'failed')),
    attempts        INTEGER NOT NULL DEFAULT 0,
    last_attempt_at INTEGER NOT NULL DEFAULT 0,
    error           TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL,
    PRIMARY KEY (biz_id, lead_id, event_name),
    FOREIGN KEY (biz_id, lead_id) REFERENCES leads(biz_id, lead_id)
);
