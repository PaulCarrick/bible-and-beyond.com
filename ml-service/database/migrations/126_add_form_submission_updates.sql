-- A form sent in again replaces the one it was filled in from (public_forms.py; 2026-12-17, the owner's request: staff
-- fill in the ministry part of a submission's filled-in PDF and press its Submit button). When and by what it was last
-- replaced; NULL until it is. Safe to run twice.
ALTER TABLE api_form_submissions ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ;
ALTER TABLE api_form_submissions ADD COLUMN IF NOT EXISTS updated_by TEXT;
