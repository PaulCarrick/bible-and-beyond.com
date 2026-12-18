-- Team sign-ups sent to Planning Center (2026-12-18, the owner's request: "When a user signs up for a position by
-- clicking and saving in FSB. I want a real time sync to apply it to the teams schedule. If there isn't a schedule yet
-- for that date, then we need to queue a retry on the next scheduled sync"; and a task removed on the site takes the
-- person off the plan again).
--
-- admin_tasks.team_position_id: the team position a task stands for (a team_positions row that came from Planning
--   Center), or NULL for a task that is the site's alone.
-- planning_center_signups: one row for each scheduled task of such a task (planning_center_signups.py):
--   state 'new'           just signed up, to be sent at once
--         'waiting'       Planning Center had no plan on that date yet: tried again at each sync
--         'sent'          on the plan (plan_person_id; created_here when the site added it)
--         'not_sent'      refused, with the reason in message
--         'expired'       still no plan when the date came
--         'remove_failed' the scheduled task was removed but taking it off the plan failed: tried again at each sync
--   scheduled_task_id becomes NULL when the scheduled task is removed (however it is removed); a 'sent' row is then
--   taken off the plan and deleted, any other row just deleted.
--
-- Safe to run more than once.

ALTER TABLE admin_tasks ADD COLUMN IF NOT EXISTS team_position_id INTEGER REFERENCES team_positions (id) ON DELETE SET NULL;

CREATE TABLE IF NOT EXISTS planning_center_signups (
  id SERIAL PRIMARY KEY,
  scheduled_task_id INTEGER UNIQUE REFERENCES admin_scheduled_tasks (id) ON DELETE SET NULL,
  user_id INTEGER,
  person_id TEXT,
  team_id TEXT NOT NULL,
  position_id TEXT,
  position_name TEXT NOT NULL DEFAULT '',
  on_date DATE NOT NULL,
  state TEXT NOT NULL DEFAULT 'new'
    CHECK (state IN ('new', 'waiting', 'sent', 'not_sent', 'expired', 'remove_failed')),
  service_type_id TEXT,
  plan_id TEXT,
  plan_person_id TEXT,
  created_here BOOLEAN NOT NULL DEFAULT false,
  message TEXT NOT NULL DEFAULT '',
  tried_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS planning_center_signups_state ON planning_center_signups (state);
CREATE INDEX IF NOT EXISTS planning_center_signups_user ON planning_center_signups (user_id, on_date);
