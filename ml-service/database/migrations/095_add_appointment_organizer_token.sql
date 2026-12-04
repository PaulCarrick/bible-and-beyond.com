-- The organizer's own no-login links in their copy of an invitation (appointments.py, added 2026-12-04 at the
-- owner's request): Change the time and Cancel the appointment, for that one appointment only.
ALTER TABLE appointments ADD COLUMN IF NOT EXISTS organizer_token TEXT;
UPDATE appointments SET organizer_token = replace(gen_random_uuid()::text, '-', '') || replace(gen_random_uuid()::text, '-', '')
  WHERE organizer_token IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS appointments_organizer_token ON appointments (organizer_token);
