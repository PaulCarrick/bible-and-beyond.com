-- Who is emailed when a form is sent in (form_submission_emails.py; 2026-12-16, the owner's request): the Drupal
-- users chosen on the API form's Edit page, by Drupal user id. Their names and addresses are read from Drupal when a
-- form arrives, so they are never kept here. Empty means no one. Safe to run twice.
ALTER TABLE api_form_templates ADD COLUMN IF NOT EXISTS notify_uids INTEGER[] NOT NULL DEFAULT '{}';
