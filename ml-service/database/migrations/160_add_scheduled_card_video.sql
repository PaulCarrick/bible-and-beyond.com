-- A scheduled verse card may go as its video with music (scheduled_cards.py, 2026-12-22, the owner's request): the
-- video of the card (card_videos.py), or NULL for the picture. A video deleted meanwhile leaves the picture to go.
--
-- Safe to run more than once. Apply with:
--   psql -d bibleandbeyond -v ON_ERROR_STOP=1 -f database/migrations/160_add_scheduled_card_video.sql

ALTER TABLE scheduled_cards ADD COLUMN IF NOT EXISTS video_id INTEGER REFERENCES card_videos (id) ON DELETE SET NULL;
