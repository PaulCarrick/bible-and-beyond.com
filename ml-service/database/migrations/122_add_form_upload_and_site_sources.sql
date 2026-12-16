-- Two more ways a form comes in (2026-12-16, the owner's request, so members always know their form went through):
-- 'upload', a filled-in copy uploaded on My forms, and 'site', a form filled in on the site itself; and 'admin', a
-- filled-in copy an administrator uploaded on the API forms page (one a person saved but could not send). Safe to run
-- twice.
ALTER TABLE api_form_submissions DROP CONSTRAINT IF EXISTS api_form_submissions_source_check;
ALTER TABLE api_form_submissions ADD CONSTRAINT api_form_submissions_source_check
  CHECK (source IN ('api', 'public', 'upload', 'site', 'admin'));
