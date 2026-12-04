-- Files attached to an appointment (appointments.py, added 2026-12-04 at the owner's request). The files themselves
-- are in the appointment files folder (data/appointment-files/<appointment id>/<stored_name>), never in a database;
-- they and these rows are deleted a month after the appointment. Not in schema.sql; make-public-data.sh leaves the
-- rows out.
CREATE TABLE IF NOT EXISTS appointment_files (
  id SERIAL PRIMARY KEY,
  appointment_id INTEGER NOT NULL REFERENCES appointments (id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  media_type TEXT NOT NULL,
  size_bytes INTEGER NOT NULL,
  stored_name TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS appointment_files_by_appointment ON appointment_files (appointment_id);
