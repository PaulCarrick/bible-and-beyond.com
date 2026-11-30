-- "Send the sign-up sheet" with a task's reminders (added 2026-11-30 at the owner's request): for each of the two
-- notifications, whether its reminder email carries the sign-up sheet of the task's group for the scheduled day, made
-- with Hide emails and phones (signup_sheet.day_sheet). Off by default.
--
-- Safe to run more than once. Apply with:
--   psql -d bibleandbeyond -v ON_ERROR_STOP=1 -f database/migrations/079_add_task_notice_sheets.sql

ALTER TABLE admin_tasks ADD COLUMN IF NOT EXISTS first_notice_sheet BOOLEAN NOT NULL DEFAULT false;

ALTER TABLE admin_tasks ADD COLUMN IF NOT EXISTS second_notice_sheet BOOLEAN NOT NULL DEFAULT false;
