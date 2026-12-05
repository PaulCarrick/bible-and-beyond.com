-- Import from Planning Center on My appointments (planning_center_group_events.py; 2026-12-05, the owner's request:
-- "import all events for a given user from all their groups ... ignoring any that are already there"): the events of
-- every Planning Center group the member is in, copied in when they press the button. Kept apart from appointments:
-- no invitations, answers or reminders from this site (Planning Center Groups sends its own). An event already
-- imported is recognised by Planning Center's event id and skipped. Safe to run twice.
CREATE TABLE IF NOT EXISTS planning_center_group_events (
  id SERIAL PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
  event_id TEXT NOT NULL,
  group_id TEXT NOT NULL DEFAULT '',
  group_name TEXT NOT NULL DEFAULT '',
  name TEXT NOT NULL DEFAULT '',
  starts_at TIMESTAMPTZ NOT NULL,
  ends_at TIMESTAMPTZ,
  timezone TEXT NOT NULL DEFAULT 'UTC',
  location_name TEXT NOT NULL DEFAULT '',
  description_text TEXT NOT NULL DEFAULT '',
  imported_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (user_id, event_id)
);

CREATE INDEX IF NOT EXISTS planning_center_group_events_by_member
  ON planning_center_group_events (user_id, starts_at);
