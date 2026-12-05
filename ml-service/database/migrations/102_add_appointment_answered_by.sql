-- Answers set by an administrator on the Drupal Appointments page (2026-12-05): who set it (their Drupal name),
-- NULL when the member answered themselves. Safe to run twice.
ALTER TABLE appointment_invitations ADD COLUMN IF NOT EXISTS answered_by TEXT;
