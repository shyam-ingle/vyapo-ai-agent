-- Postgres version of ../004_model_usage.sql
CREATE TABLE model_usage (
    biz_id TEXT NOT NULL REFERENCES businesses(biz_id),
    day    TEXT NOT NULL,
    calls  INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (biz_id, day)
);
ALTER TABLE model_usage ENABLE ROW LEVEL SECURITY;
