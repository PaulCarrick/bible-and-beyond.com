-- The encryption password of a member chosen to be emailed about forms sent in (form_submission_emails.py;
-- 2026-12-17, the owner's request): the filled-in PDF attached to those emails is encrypted with it, so nothing
-- secret travels with the email. Set on My account. Kept encrypted (pii.encrypt), since the site needs the password
-- itself to encrypt each PDF; NULL when none is set. Safe to run twice.
ALTER TABLE users ADD COLUMN IF NOT EXISTS form_encryption_password TEXT;
