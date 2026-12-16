-- The external API, version 1 (2026-12-16, the owner's request): other applications, used by a Drupal administrator
-- or Website administrator, fetch PDF form templates, send in the data of a filled-in form and fetch it back as a
-- filled-in PDF. Safe to run twice. Not in schema.sql, like the other account tables.

-- API tokens: each made by one Drupal user on the Drupal "API tokens" page and sent by the other application as
-- "Authorization: Bearer <token>". Only the SHA-256 of the token is kept, so a copy of this table lets no one in.
-- Every request also asks Drupal whether that user is still active and may use the API (api_tokens.py).
CREATE TABLE IF NOT EXISTS api_tokens (
  id SERIAL PRIMARY KEY,
  drupal_uid INTEGER NOT NULL,
  drupal_name TEXT NOT NULL DEFAULT '',
  name TEXT NOT NULL,
  token_hash TEXT NOT NULL UNIQUE,
  token_start TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  expires_at TIMESTAMPTZ,
  last_used_at TIMESTAMPTZ,
  revoked_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS api_tokens_drupal_uid ON api_tokens (drupal_uid);

-- Form templates: a PDF uploaded on the Drupal "API forms" page. The file is kept in data/api-forms/templates
-- (api_forms.py); a new upload is a new file, and the old one is kept while a submission was made with it.
CREATE TABLE IF NOT EXISTS api_form_templates (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  file_name TEXT NOT NULL,
  original_name TEXT NOT NULL DEFAULT '',
  file_size BIGINT NOT NULL,
  page_count INTEGER NOT NULL,
  fields JSONB NOT NULL DEFAULT '[]',
  is_accepting BOOLEAN NOT NULL DEFAULT true,
  created_by TEXT NOT NULL DEFAULT '',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Submissions: the data sent in for one form, encrypted (pii.encrypt: it is likely to hold people's names, addresses
-- and phone numbers), with the template file it was made against, so a filled-in PDF can always be made again.
-- Deleting a template deletes its submissions.
CREATE TABLE IF NOT EXISTS api_form_submissions (
  id SERIAL PRIMARY KEY,
  template_id TEXT NOT NULL REFERENCES api_form_templates (id) ON DELETE CASCADE,
  template_file TEXT NOT NULL,
  data TEXT NOT NULL,
  token_id INTEGER REFERENCES api_tokens (id) ON DELETE SET NULL,
  submitted_by TEXT NOT NULL DEFAULT '',
  submitted_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS api_form_submissions_template ON api_form_submissions (template_id, submitted_at DESC);
