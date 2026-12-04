-- What the pipeline understood, decided, wrote and checked for each turn (shown in the panel's turn trace).
ALTER TABLE turn_traces ADD COLUMN detail_json TEXT NOT NULL DEFAULT '{}';
