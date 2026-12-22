-- Card videos kept on My cards for a month (card_videos.py, 2026-12-22, the owner's request), so one can be used in a
-- group message, a scheduled email or a notice. The files stay in data/card-videos. A video deleted, or past its
-- month, leaves the messages it was chosen for without it. Rows left out by make-public-data.sh.
--
-- Safe to run more than once. Apply with:
--   psql -d bibleandbeyond -v ON_ERROR_STOP=1 -f database/migrations/156_add_card_videos.sql

CREATE TABLE IF NOT EXISTS card_videos (
  id SERIAL PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
  -- The random name of its file, and the code in its public address.
  key TEXT NOT NULL UNIQUE,
  -- The verse, or the start of the member's own message.
  title TEXT NOT NULL,
  song_title TEXT NOT NULL DEFAULT '',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  -- Moved on each time the video goes out in a message.
  keep_until TIMESTAMPTZ NOT NULL DEFAULT now() + interval '1 month'
);
CREATE INDEX IF NOT EXISTS card_videos_by_user ON card_videos (user_id, created_at DESC);

ALTER TABLE group_schedules ADD COLUMN IF NOT EXISTS saved_video_id INTEGER REFERENCES card_videos (id) ON DELETE SET NULL;
ALTER TABLE member_notices ADD COLUMN IF NOT EXISTS saved_video_id INTEGER REFERENCES card_videos (id) ON DELETE SET NULL;
