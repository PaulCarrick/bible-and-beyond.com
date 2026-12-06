-- The Bible a member wants the site's Bible lists to start on (Default version on My account; 2026-12-06, the
-- owner's request). A published Bible of this site or a YouVersion Bible the site offers ("YV-111"); NULL for the
-- site's own (the BSB). Where a list does not offer the chosen Bible, it starts on the BSB as before. Safe to run twice.
ALTER TABLE users ADD COLUMN IF NOT EXISTS default_bible TEXT;
