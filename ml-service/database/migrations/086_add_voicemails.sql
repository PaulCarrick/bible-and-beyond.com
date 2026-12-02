-- Voicemail (voicemail.py, added 2026-12-02): a message left by someone who called the site's voice number when no
-- admin page answered. The recording is a file in data/voicemail (never in a database); the caller's number is
-- encrypted like every other (pii.py). Not in schema.sql, like the account tables; make-public-data.sh leaves its
-- rows out.
CREATE TABLE IF NOT EXISTS voicemails (
  id BIGSERIAL PRIMARY KEY,
  from_number TEXT NOT NULL,
  from_lookup TEXT NOT NULL,
  call_session_id TEXT,
  file_name TEXT NOT NULL,
  duration_seconds INTEGER NOT NULL DEFAULT 0,
  received_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  heard_at TIMESTAMPTZ,
  heard_by TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS voicemails_received_at ON voicemails (received_at DESC);
