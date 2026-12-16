-- Two more ways a form comes in (2026-12-16, the owner's request, so members always know their form went through):
-- 'upload', a filled-in copy uploaded on My forms, and 'site', a form filled in on the site itself. Safe to run twice.
ALTER TABLE api_form_submissions DROP CONSTRAINT IF EXISTS api_form_submissions_source_check;
ALTER TABLE api_form_submissions ADD CONSTRAINT api_form_submissions_source_check
  CHECK (source IN ('api', 'public', 'upload', 'site'));
