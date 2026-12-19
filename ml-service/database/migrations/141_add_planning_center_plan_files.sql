-- The files and links attached to the songs of Planning Center plans (added 2026-12-19 at the owner's request: "In
-- the plans in planning center, often for a song I see an attached MP3 or a link to a song ... just list them
-- don't download them unless the admin requests it"). Read by planning_center_songs.sync_plan_files, shown on the
-- Planning Center Songs page. Only names and links are kept; a file is fetched the first time an administrator
-- downloads it and kept in data/planning-center-songs (cached_file). Nothing is deleted, here or in Planning Center.
--
-- Safe to run more than once. Apply with:
--   psql -d bibleandbeyond -v ON_ERROR_STOP=1 -f database/migrations/141_add_planning_center_plan_files.sql

-- One file or link on a song item of a plan. source 'file' can be downloaded; source 'link' is a web address (a
-- video or a song on another site) shown as a link only.
CREATE TABLE IF NOT EXISTS planning_center_plan_files (
  id SERIAL PRIMARY KEY,
  attachment_id TEXT NOT NULL,
  plan_id TEXT NOT NULL,
  plan_date DATE,
  plan_title TEXT NOT NULL DEFAULT '',
  service_type TEXT NOT NULL DEFAULT '',
  item_title TEXT NOT NULL DEFAULT '',
  song_id TEXT NOT NULL DEFAULT '',
  source TEXT NOT NULL CHECK (source IN ('file', 'link')),
  file_name TEXT NOT NULL DEFAULT '',
  content_type TEXT NOT NULL DEFAULT '',
  file_size BIGINT,
  link_url TEXT NOT NULL DEFAULT '',
  cached_file TEXT,
  cached_at TIMESTAMPTZ,
  imported_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (plan_id, attachment_id)
);

CREATE INDEX IF NOT EXISTS planning_center_plan_files_date ON planning_center_plan_files (plan_date);

-- Plans already read once their date had passed, so a later sync does not read them again.
CREATE TABLE IF NOT EXISTS planning_center_plans_read (
  plan_id TEXT PRIMARY KEY,
  read_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
