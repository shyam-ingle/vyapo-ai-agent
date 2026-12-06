-- Postgres version of ../002_channels.sql: contacts are identified by business + channel + sender ID.
ALTER TABLE contacts ADD COLUMN channel TEXT NOT NULL DEFAULT 'whatsapp' CHECK (channel IN ('whatsapp', 'web'));
ALTER TABLE contacts ADD COLUMN external_id TEXT NOT NULL DEFAULT '';
UPDATE contacts SET external_id = phone;
ALTER TABLE contacts ALTER COLUMN external_id DROP DEFAULT;
ALTER TABLE contacts ALTER COLUMN phone SET DEFAULT '';
ALTER TABLE contacts DROP CONSTRAINT contacts_biz_id_phone_key;
ALTER TABLE contacts ADD CONSTRAINT contacts_biz_channel_external_key UNIQUE (biz_id, channel, external_id);
