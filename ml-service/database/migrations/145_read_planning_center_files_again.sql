-- Uploaded files were taken for links (found 2026-12-20, Paul: the MP4 of Amazing God opened Planning Center
-- instead of playing). Planning Center sets linked_url (the arrangement's page) and remote_link (a hash) on every
-- uploaded file, and the sync took either as the sign of a link, so every MP3, video and PDF was kept as a link to
-- the arrangement's page, and the true links (Spotify, YouTube) got that page too instead of their own address.
-- The sync now decides by Planning Center's type. This puts the arrangements and recent plans back to be read
-- again: the wrong links are deleted and the next Sync songs reads every arrangement's files, links and keys once
-- more (adding only). Nothing the site cached is lost.
--
-- Safe to run more than once: it does its work only the first time (planning_center_arrangements.files_read_again
-- is added by it).

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_name = 'planning_center_arrangements' AND column_name = 'files_read_again'
  ) THEN
    ALTER TABLE planning_center_arrangements ADD COLUMN files_read_again BOOLEAN NOT NULL DEFAULT true;
    DELETE FROM planning_center_arrangement_links;
    UPDATE planning_center_arrangements SET links_read_at = NULL, keys_read_at = NULL;
    DELETE FROM planning_center_plan_files WHERE source = 'link';
    DELETE FROM planning_center_plans_read;
  END IF;
END
$$;
