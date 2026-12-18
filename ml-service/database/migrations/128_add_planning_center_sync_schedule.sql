-- A schedule for the Planning Center sync (2026-12-18, the owner's request: "add a scheduled sync button to the
-- sync page ... daily, weekly, monthly ... the day of the week or the day of the month ... a time ... run the sync as
-- a background job"; its days are chosen as a task's are on the Tasks page, admin_tasks.py, plus every day). One row
-- at most: planning_center_sync_schedule.py; the five-minute job (scripts/send_devotional_emails.py) starts the sync
-- when next_run_at has come. Safe to run twice.
CREATE TABLE IF NOT EXISTS planning_center_sync_schedule (
  id INTEGER PRIMARY KEY DEFAULT 1 CHECK (id = 1),
  repeat TEXT NOT NULL CHECK (repeat IN ('daily', 'weekly', 'monthly_day', 'monthly_weekday')),
  -- As admin_tasks: every interval_count weeks or months; weekdays 0 Monday to 6 Sunday; weeks_of_month 1 to 4 and
  -- 5 the last; day_of_month 1 to 31 (29 to 31 the last day in shorter months); nothing before first_date.
  interval_count SMALLINT NOT NULL DEFAULT 1,
  weekdays SMALLINT[],
  weeks_of_month SMALLINT[],
  day_of_month SMALLINT CHECK (day_of_month BETWEEN 1 AND 31),
  first_date DATE NOT NULL,
  run_time TIME NOT NULL,
  timezone TEXT NOT NULL,
  next_run_at TIMESTAMPTZ NOT NULL,
  last_run_at TIMESTAMPTZ,
  last_result TEXT NOT NULL DEFAULT '',
  set_by TEXT NOT NULL DEFAULT '',
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
