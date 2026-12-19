-- Planning Center Songs (added 2026-12-19 at the owner's request): the songs of Planning Center Services, their
-- arrangements and what each arrangement has (lyrics, chord chart, scores, audio, other attachments), read by
-- planning_center_songs.py. Only names and what is there are kept; a file is fetched from Planning Center the first
-- time an administrator downloads it and kept in data/planning-center-songs (cached_file). Nothing is ever deleted
-- by the sync, here or in Planning Center.
--
-- Safe to run more than once. Apply with:
--   psql -d bibleandbeyond -v ON_ERROR_STOP=1 -f database/migrations/140_add_planning_center_songs.sql

CREATE TABLE IF NOT EXISTS planning_center_songs (
  id SERIAL PRIMARY KEY,
  song_id TEXT NOT NULL UNIQUE,
  title TEXT NOT NULL,
  author TEXT NOT NULL DEFAULT '',
  ccli_number TEXT NOT NULL DEFAULT '',
  imported_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS planning_center_arrangements (
  id SERIAL PRIMARY KEY,
  song_ref INTEGER NOT NULL REFERENCES planning_center_songs (id) ON DELETE CASCADE,
  arrangement_id TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  imported_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS planning_center_arrangements_song ON planning_center_arrangements (song_ref);

-- One thing an arrangement has. source 'text': Planning Center's own lyrics or chord chart text (attachment_id '');
-- source 'attachment': a file attached to the arrangement.
CREATE TABLE IF NOT EXISTS planning_center_song_items (
  id SERIAL PRIMARY KEY,
  arrangement_ref INTEGER NOT NULL REFERENCES planning_center_arrangements (id) ON DELETE CASCADE,
  kind TEXT NOT NULL CHECK (kind IN ('lyrics', 'chord_chart', 'score', 'audio', 'other')),
  source TEXT NOT NULL CHECK (source IN ('text', 'attachment')),
  attachment_id TEXT NOT NULL DEFAULT '',
  file_name TEXT NOT NULL DEFAULT '',
  content_type TEXT NOT NULL DEFAULT '',
  file_size BIGINT,
  cached_file TEXT,
  cached_at TIMESTAMPTZ,
  imported_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (arrangement_ref, source, kind, attachment_id)
);

CREATE INDEX IF NOT EXISTS planning_center_song_items_kind ON planning_center_song_items (kind);
