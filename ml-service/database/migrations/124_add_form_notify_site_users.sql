-- Who is emailed when a form is sent in, now chosen among the site's own accounts (form_submission_emails.py;
-- 2026-12-17, the owner's request: "pick any site user (again multiples are allowed)", often office staff who are
-- not administrators). Site user ids (users.id). notify_uids (Drupal users, migration 119) is still read until the
-- form is next saved, when the Edit page clears it. Empty means no one. Safe to run twice.
ALTER TABLE api_form_templates ADD COLUMN IF NOT EXISTS notify_user_ids INTEGER[] NOT NULL DEFAULT '{}';
