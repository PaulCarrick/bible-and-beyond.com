-- Voice calls through Telnyx (voice.py, added 2026-12-02): one row per call the site places, so the webhook knows
-- what to say when the call is answered and the result is kept. The number is encrypted like every other
-- (pii.py). Rows older than 30 days are deleted when a new call is placed. Not in schema.sql, like the account
-- tables; make-public-data.sh leaves its rows out.
CREATE TABLE IF NOT EXISTS voice_calls (
  id BIGSERIAL PRIMARY KEY,
  token TEXT NOT NULL UNIQUE,
  user_id BIGINT REFERENCES users(id) ON DELETE SET NULL,
  to_number TEXT NOT NULL,
  to_lookup TEXT NOT NULL,
  words TEXT NOT NULL,
  purpose TEXT NOT NULL DEFAULT '',
  call_control_id TEXT,
  status TEXT NOT NULL DEFAULT 'placing',
  result TEXT NOT NULL DEFAULT '',
  plays SMALLINT NOT NULL DEFAULT 0,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  ended_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS voice_calls_created_at ON voice_calls (created_at);
