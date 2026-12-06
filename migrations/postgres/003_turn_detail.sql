-- Postgres version of ../003_turn_detail.sql
ALTER TABLE turn_traces ADD COLUMN detail_json TEXT NOT NULL DEFAULT '{}';
