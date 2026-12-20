-- Team songs (added 2026-12-20 at the owner's request): a team may let its members view the Planning Center songs
-- (lyrics, chord charts and attachments) on the site, from Team songs in the account menu (team_songs.py). The
-- checkbox "Can View Songs" on Change the team; unticked to start, never synced with Planning Center.
-- Song files that are videos get a kind of their own, so they can be played on that page (they were "other").
--
-- Safe to run more than once. Apply with:
--   psql -d bibleandbeyond -v ON_ERROR_STOP=1 -f database/migrations/142_add_team_song_viewing.sql

ALTER TABLE member_groups ADD COLUMN IF NOT EXISTS can_view_songs BOOLEAN NOT NULL DEFAULT false;

ALTER TABLE planning_center_song_items DROP CONSTRAINT IF EXISTS planning_center_song_items_kind_check;
ALTER TABLE planning_center_song_items ADD CONSTRAINT planning_center_song_items_kind_check
  CHECK (kind IN ('lyrics', 'chord_chart', 'score', 'audio', 'video', 'other'));

UPDATE planning_center_song_items SET kind = 'video'
WHERE kind = 'other' AND source = 'attachment'
  AND (lower(content_type) LIKE 'video/%' OR lower(file_name) ~ '\.(mp4|m4v|mov|webm)$');
