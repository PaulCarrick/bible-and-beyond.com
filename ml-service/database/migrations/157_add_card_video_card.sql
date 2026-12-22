-- The saved card a card video was made from (card_videos.py, 2026-12-22, the owner's request), so a new video of the same
-- card replaces its old one. NULL for the videos made before this, and once the card is deleted.
--
-- Safe to run more than once. Apply with:
--   psql -d bibleandbeyond -v ON_ERROR_STOP=1 -f database/migrations/157_add_card_video_card.sql

ALTER TABLE card_videos ADD COLUMN IF NOT EXISTS card_id INTEGER REFERENCES saved_cards (id) ON DELETE SET NULL;
CREATE UNIQUE INDEX IF NOT EXISTS card_videos_one_a_card ON card_videos (card_id);
