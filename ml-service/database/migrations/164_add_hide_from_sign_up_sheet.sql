-- "Hide from sign-up sheet" on a task (2026-12-22, the owner's request, for a task such as Clipboard Preparer, whose
-- person makes the sheet): while it is on, the task is on none of its group's sign-up sheets. Nothing else changes.
-- Off for every task to start. Safe to run more than once.

ALTER TABLE admin_tasks ADD COLUMN IF NOT EXISTS hide_from_sign_up_sheet BOOLEAN NOT NULL DEFAULT false;
