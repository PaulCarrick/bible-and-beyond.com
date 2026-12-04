-- Appointments members make with other members or with a group they are in (appointments.py, added 2026-12-04 at
-- the owner's request). Not in schema.sql, like the other account tables; make-public-data.sh leaves the rows out.

-- One appointment: who made it (the organizer), what, when (in the time zone it was made in), how long, an optional
-- note and when to remind everyone (minutes before; NULL for no reminder).
CREATE TABLE IF NOT EXISTS appointments (
  id SERIAL PRIMARY KEY,
  organizer_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
  title TEXT NOT NULL,
  starts_at TIMESTAMPTZ NOT NULL,
  timezone TEXT NOT NULL,
  duration_minutes INTEGER NOT NULL DEFAULT 60 CHECK (duration_minutes BETWEEN 5 AND 1440),
  note_html TEXT NOT NULL DEFAULT '',
  note_text TEXT NOT NULL DEFAULT '',
  reminder_minutes INTEGER CHECK (reminder_minutes IS NULL OR reminder_minutes BETWEEN 5 AND 20160),
  reminder_sent_at TIMESTAMPTZ,
  cancelled_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS appointments_by_organizer ON appointments (organizer_id, starts_at);
CREATE INDEX IF NOT EXISTS appointments_waiting_for_reminder ON appointments (starts_at)
  WHERE reminder_minutes IS NOT NULL AND reminder_sent_at IS NULL AND cancelled_at IS NULL;

-- Each member invited: required or optional, their answer, the group they were invited through (NULL when chosen by
-- name), and the token of the Confirm and Decline links in their email or text (no login needed).
CREATE TABLE IF NOT EXISTS appointment_invitations (
  id SERIAL PRIMARY KEY,
  appointment_id INTEGER NOT NULL REFERENCES appointments (id) ON DELETE CASCADE,
  user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
  group_id INTEGER REFERENCES member_groups (id) ON DELETE SET NULL,
  required BOOLEAN NOT NULL DEFAULT true,
  status TEXT NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting', 'confirmed', 'declined')),
  token TEXT NOT NULL UNIQUE,
  notified_at TIMESTAMPTZ,
  notice_result TEXT NOT NULL DEFAULT '',
  answered_at TIMESTAMPTZ,
  UNIQUE (appointment_id, user_id)
);
CREATE INDEX IF NOT EXISTS appointment_invitations_by_user ON appointment_invitations (user_id);

-- A new time an invitee proposed (Reschedule). The organizer accepts or declines it on the page or through the links
-- in their email or text (token, no login needed). Accepting moves the appointment and asks everyone again.
CREATE TABLE IF NOT EXISTS appointment_proposals (
  id SERIAL PRIMARY KEY,
  appointment_id INTEGER NOT NULL REFERENCES appointments (id) ON DELETE CASCADE,
  invitation_id INTEGER NOT NULL REFERENCES appointment_invitations (id) ON DELETE CASCADE,
  starts_at TIMESTAMPTZ NOT NULL,
  timezone TEXT NOT NULL,
  message TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting', 'accepted', 'declined', 'replaced')),
  token TEXT NOT NULL UNIQUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  answered_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS appointment_proposals_by_appointment ON appointment_proposals (appointment_id, status);
