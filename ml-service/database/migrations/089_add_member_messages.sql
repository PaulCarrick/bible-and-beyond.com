-- Messages from the site's administrators to one member (member_messages.py, added 2026-12-03): written in Drupal's
-- Site users (Message user), shown to the member in a banner at the top of the site the next time a page opens
-- while they are logged in (read_at set as it is shown), and all of them on My messages. Not in schema.sql, like the
-- other account tables; make-public-data.sh leaves the rows out.
CREATE TABLE IF NOT EXISTS member_messages (
  id SERIAL PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
  html TEXT NOT NULL,
  text TEXT NOT NULL,
  sent_by TEXT NOT NULL DEFAULT '',
  -- How it is shown: notification (green), warning (yellow) or important (red).
  level TEXT NOT NULL DEFAULT 'notification' CHECK (level IN ('notification', 'warning', 'important')),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  read_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS member_messages_by_user ON member_messages (user_id, created_at DESC);
