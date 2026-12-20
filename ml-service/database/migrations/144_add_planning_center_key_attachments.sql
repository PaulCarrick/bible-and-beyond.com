-- Files and links on an arrangement's keys (2026-12-20, the owner's request: "You should be pulling all
-- arrangements"; Amazing God's MP3, video, score and charts were on its key, Bb, not on the arrangement). In
-- Planning Center an arrangement has keys, and each key has its own attachments. They are kept with the
-- arrangement's own, with the key's name (key_name, '' for the arrangement's own). keys_read_at: when an
-- arrangement's keys were read (once; the arrangements already here are read at the next song sync).
--
-- Safe to run more than once.

ALTER TABLE planning_center_arrangements ADD COLUMN IF NOT EXISTS keys_read_at TIMESTAMPTZ;
ALTER TABLE planning_center_song_items ADD COLUMN IF NOT EXISTS key_name TEXT NOT NULL DEFAULT '';
ALTER TABLE planning_center_arrangement_links ADD COLUMN IF NOT EXISTS key_name TEXT NOT NULL DEFAULT '';
