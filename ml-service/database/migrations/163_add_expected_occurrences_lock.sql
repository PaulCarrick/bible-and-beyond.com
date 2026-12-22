-- "Don't sync with Planning Center" beside a task's Expected occurrences (2026-12-22, the owner's request: "planning
-- center is overriding the expected number of occurrences ... I need a way to lock that particular field"). While
-- true, planning_center_signups.update_expected (the main sync, Sync Team and Generate tasks) leaves the number
-- alone, and My schedule offers a date until that number is reached, even when Planning Center's places are filled.
-- Set by itself when the number of a task that stands for a Planning Center position is changed on the site
-- (admin_tasks.py). Off for every task to start: numbers a sync replaced before cannot be told from its own.
--
-- Safe to run more than once. Apply with:
--   psql -d bibleandbeyond -v ON_ERROR_STOP=1 -f database/migrations/163_add_expected_occurrences_lock.sql

ALTER TABLE admin_tasks ADD COLUMN IF NOT EXISTS expected_occurrences_locked BOOLEAN NOT NULL DEFAULT false;
