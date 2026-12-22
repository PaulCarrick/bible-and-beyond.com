-- Birthday Reminders (birthday_reminders.py, 2026-12-22, the owner's request): a checkbox on a group or team, off to
-- start. While it is on, its leader is emailed 3 days before each member's birthday, at 8:00 AM in the leader's time
-- zone (birthday_reminders_timezone, kept when the group is saved; NULL uses the site's usual one).
--
-- birthday_reminders_sent keeps which birthdays were told, so each goes once: sent_at is set before sending and taken
-- off when the email could not go; tried_at spaces the next tries. No name, address or birth year is kept.
--
-- Safe to run more than once. Apply with:
--   psql -d bibleandbeyond -v ON_ERROR_STOP=1 -f database/migrations/162_add_birthday_reminders.sql

ALTER TABLE member_groups ADD COLUMN IF NOT EXISTS birthday_reminders BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE member_groups ADD COLUMN IF NOT EXISTS birthday_reminders_timezone TEXT;

CREATE TABLE IF NOT EXISTS birthday_reminders_sent (
  group_id INTEGER NOT NULL REFERENCES member_groups (id) ON DELETE CASCADE,
  user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
  birthday_on DATE NOT NULL,
  tried_at TIMESTAMPTZ NOT NULL,
  sent_at TIMESTAMPTZ,
  PRIMARY KEY (group_id, user_id, birthday_on)
);
