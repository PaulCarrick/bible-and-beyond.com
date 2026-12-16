-- Forms sent in from the PDF's own Submit button, with no API token (2026-12-16, the owner's request; public_forms.py).
-- Only a template marked public takes them. Safe to run twice.

-- Whether anyone may send the form in from its PDF's Submit button (off to start).
ALTER TABLE api_form_templates ADD COLUMN IF NOT EXISTS is_public BOOLEAN NOT NULL DEFAULT false;

-- Where a submission came from: an application with an API token, or the public through the PDF's Submit button.
ALTER TABLE api_form_submissions ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'api';
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'api_form_submissions_source_check') THEN
    ALTER TABLE api_form_submissions ADD CONSTRAINT api_form_submissions_source_check CHECK (source IN ('api', 'public'));
  END IF;
END $$;

-- A keyed fingerprint of the data (pii's lookup key), so the same form sent twice is kept once. Not the data itself.
ALTER TABLE api_form_submissions ADD COLUMN IF NOT EXISTS data_fingerprint TEXT;
CREATE INDEX IF NOT EXISTS api_form_submissions_fingerprint ON api_form_submissions (template_id, data_fingerprint);
