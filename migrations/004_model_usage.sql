-- Paid model calls per business per UTC day, for the daily cap.
CREATE TABLE model_usage (
    biz_id TEXT NOT NULL REFERENCES businesses(biz_id),
    day    TEXT NOT NULL,
    calls  INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (biz_id, day)
);
