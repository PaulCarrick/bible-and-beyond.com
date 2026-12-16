-- My forms (2026-12-16, the owner's request; my_forms.py): a member connected to Planning Center downloads the API
-- forms offered to their membership and sees what they sent in. The download's hidden id records the member who
-- downloaded it, and a form sent in with that id records them too. Left NULL for a visitor not logged in, and set to
-- NULL if the account is deleted, so the church keeps the form. Safe to run twice.
ALTER TABLE api_form_download_keys ADD COLUMN IF NOT EXISTS user_id INTEGER REFERENCES users (id) ON DELETE SET NULL;
ALTER TABLE api_form_submissions ADD COLUMN IF NOT EXISTS user_id INTEGER REFERENCES users (id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS api_form_submissions_user ON api_form_submissions (user_id, submitted_at) WHERE user_id IS NOT NULL;
