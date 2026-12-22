-- "Send me a copy" (email_copies.py, 2026-12-22, the owner's request): who gets a copy of a scheduled group email or of
-- a task's reminders each time they go. One row for each administrator who ticked the box; email is encrypted (pii.py).
-- A verse card to be sent later keeps the choice itself: its copy goes to the member who scheduled it.
--
-- Safe to run more than once. Apply with:
--   psql -d bibleandbeyond -v ON_ERROR_STOP=1 -f database/migrations/161_add_email_copies.sql

CREATE TABLE IF NOT EXISTS email_copies (
  id SERIAL PRIMARY KEY,
  schedule_id INTEGER REFERENCES group_schedules (id) ON DELETE CASCADE,
  task_id INTEGER REFERENCES admin_tasks (id) ON DELETE CASCADE,
  admin_uid INTEGER NOT NULL,
  email TEXT NOT NULL,
  CONSTRAINT email_copies_one_item CHECK ((schedule_id IS NULL) <> (task_id IS NULL)),
  UNIQUE (schedule_id, admin_uid),
  UNIQUE (task_id, admin_uid)
);

ALTER TABLE scheduled_cards ADD COLUMN IF NOT EXISTS send_copy BOOLEAN NOT NULL DEFAULT false;
