-- The Planning Center sync is started by hand (the Sync button on Sync with Planning Center; 2026-12-05, the owner's
-- choice): the results so far of the sync running or last run, for that page (counts, the people left out with
-- their names and why, how many done of how many). Safe to run twice.
ALTER TABLE planning_center_sync_state ADD COLUMN IF NOT EXISTS pass_result JSONB NOT NULL DEFAULT '{}'::jsonb;
