-- Planning Center sync (planning_center_sync.py; 2026-12-05, the owner's request): a background job goes through
-- every person in Planning Center People in batches, makes a site account for each one who has none, connects it
-- and imports their schedule and group events.
--
-- planning_center_sync_state: one row, where the pass through People has got to (the last person id done, as
-- Planning Center's ids are numbers, people are taken in id order), when the pass began and ended, and the last
-- run's counts. A pass is begun again a day after the last one ended. Safe to run twice.
CREATE TABLE IF NOT EXISTS planning_center_sync_state (
  id INTEGER PRIMARY KEY DEFAULT 1 CHECK (id = 1),
  last_person_id BIGINT NOT NULL DEFAULT 0,
  pass_started_at TIMESTAMPTZ,
  pass_finished_at TIMESTAMPTZ,
  last_run_at TIMESTAMPTZ,
  last_run JSONB NOT NULL DEFAULT '{}'::jsonb
);

-- When the sync made the account (NULL for every other account), so the ones it made can be found again.
ALTER TABLE users ADD COLUMN IF NOT EXISTS planning_center_sync_created_at TIMESTAMPTZ;
