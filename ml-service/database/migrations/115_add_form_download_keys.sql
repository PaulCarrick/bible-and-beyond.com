-- A hidden id stamped into each copy of a public form downloaded (2026-12-16, the owner's request; public_forms.py).
-- A form sent in from a PDF's Submit button is taken only with the id of a copy downloaded from the site, once, before
-- it expires. Only a SHA-256 of the id is kept. Safe to run twice.
CREATE TABLE IF NOT EXISTS api_form_download_keys (
  id BIGSERIAL PRIMARY KEY,
  template_id TEXT NOT NULL REFERENCES api_form_templates (id) ON DELETE CASCADE,
  key_hash TEXT NOT NULL UNIQUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  expires_at TIMESTAMPTZ NOT NULL,
  used_at TIMESTAMPTZ,
  submission_id INTEGER REFERENCES api_form_submissions (id) ON DELETE SET NULL,
  data_fingerprint TEXT
);
CREATE INDEX IF NOT EXISTS api_form_download_keys_expires ON api_form_download_keys (expires_at);

-- How many days a downloaded copy may be sent in, set on the form's Edit page (1 to 365; 7 to start).
ALTER TABLE api_form_templates ADD COLUMN IF NOT EXISTS download_days INTEGER NOT NULL DEFAULT 7;
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'api_form_templates_download_days_check') THEN
    ALTER TABLE api_form_templates ADD CONSTRAINT api_form_templates_download_days_check CHECK (download_days BETWEEN 1 AND 365);
  END IF;
END $$;
