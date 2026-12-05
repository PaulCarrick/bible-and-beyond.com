-- Import from Planning Center on My schedule (planning_center_schedule.py; 2026-12-05, the owner's request): the
-- member's own Services schedule ("My Schedule" in Planning Center), copied in when they press the button. Kept apart
-- from admin_scheduled_tasks so the items never appear on the admin Scheduled tasks page and get no reminders from
-- this site (Planning Center sends its own). An item already imported is recognised by Planning Center's schedule id
-- and skipped. Safe to run twice.
CREATE TABLE IF NOT EXISTS planning_center_schedule_items (
  id SERIAL PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
  schedule_id TEXT NOT NULL,
  plan_id TEXT NOT NULL DEFAULT '',
  on_date DATE NOT NULL,
  dates_text TEXT NOT NULL DEFAULT '',
  service_type_name TEXT NOT NULL DEFAULT '',
  team_name TEXT NOT NULL DEFAULT '',
  position_name TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'unconfirmed',
  imported_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (user_id, schedule_id)
);

CREATE INDEX IF NOT EXISTS planning_center_schedule_items_by_member
  ON planning_center_schedule_items (user_id, on_date);
