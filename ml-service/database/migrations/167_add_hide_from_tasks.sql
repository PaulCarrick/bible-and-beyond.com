-- "Hide from tasks" on a team (2026-12-25, the owner's request): a checkbox on Change the team. While it is on, the
-- team is left out of the task form's lists, its tasks out of the admin Tasks list and of Add a task on My schedule.
-- Nothing is deleted, and people already scheduled keep their places and reminders. Off for every team to start.
-- Safe to run more than once.

ALTER TABLE member_groups ADD COLUMN IF NOT EXISTS hide_from_tasks BOOLEAN NOT NULL DEFAULT false;
