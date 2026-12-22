-- Verse cards to be sent later (scheduled_cards.py, 2026-12-22, the owner's request: "ask for a date and time
-- (default to now) to send the card"). The five-minute job sends each once. The card's picture is a copy of its own in
-- data/saved-cards, so it goes as it was, whatever becomes of the card on My cards. Rows left out by
-- make-public-data.sh.
--
-- Safe to run more than once. Apply with:
--   psql -d bibleandbeyond -v ON_ERROR_STOP=1 -f database/migrations/158_add_scheduled_cards.sql

CREATE TABLE IF NOT EXISTS scheduled_cards (
  id SERIAL PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
  -- To a site user, or to a typed address (encrypted, pii.py). Both NULL: the site user's account was deleted since.
  recipient_id INTEGER REFERENCES users (id) ON DELETE SET NULL,
  email TEXT,
  send_at TIMESTAMPTZ NOT NULL,
  -- The sender's own time zone, for the words that say when.
  timezone TEXT NOT NULL,
  translation TEXT NOT NULL,
  book INTEGER NOT NULL,
  chapter INTEGER NOT NULL,
  verse INTEGER NOT NULL,
  end_verse INTEGER,
  reference TEXT NOT NULL,
  caption TEXT NOT NULL,
  -- Empty for a YouVersion Bible, whose words are not kept in the database: they are fetched again when it goes.
  words TEXT NOT NULL,
  copyright TEXT NOT NULL DEFAULT '',
  message_html TEXT,
  file_name TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  -- Set while it is being sent, so it can never go twice.
  claimed_at TIMESTAMPTZ,
  attempts INTEGER NOT NULL DEFAULT 0,
  -- When it went (or was given up), how it went ("email", "email and text"), or why it did not.
  finished_at TIMESTAMPTZ,
  sent_by TEXT,
  problem TEXT
);
CREATE INDEX IF NOT EXISTS scheduled_cards_by_user ON scheduled_cards (user_id, send_at);
CREATE INDEX IF NOT EXISTS scheduled_cards_waiting ON scheduled_cards (send_at) WHERE finished_at IS NULL;
