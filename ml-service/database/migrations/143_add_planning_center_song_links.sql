-- Links on Planning Center arrangements (2026-12-20, the owner's request: "I should see the Spotify link"): a song's
-- arrangement may have links (a Spotify track, a YouTube video, a web page) beside its files. They are kept here by
-- planning_center_songs.py and shown as links on Team songs and the admin Planning Center Songs page. Only the name
-- and address are kept; nothing is fetched from them. links_read_at: when an arrangement's links were read (once;
-- the arrangements already here when this was added are read at the next song sync).
--
-- Safe to run more than once.

ALTER TABLE planning_center_arrangements ADD COLUMN IF NOT EXISTS links_read_at TIMESTAMPTZ;

CREATE TABLE IF NOT EXISTS planning_center_arrangement_links (
  id SERIAL PRIMARY KEY,
  arrangement_ref INTEGER NOT NULL REFERENCES planning_center_arrangements (id) ON DELETE CASCADE,
  attachment_id TEXT NOT NULL,
  name TEXT NOT NULL,
  link_url TEXT NOT NULL,
  imported_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (arrangement_ref, attachment_id)
);
