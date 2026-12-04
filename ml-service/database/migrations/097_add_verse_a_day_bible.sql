-- The Bible a member's verse a day comes in (verse_a_day.py; added 2026-12-04 at the owner's request): a code of one of
-- the site's published Bibles or a YouVersion Bible (YV-<id>); NULL for the site's own (the BSB), as before.
ALTER TABLE verse_subscriptions ADD COLUMN IF NOT EXISTS bible TEXT;
