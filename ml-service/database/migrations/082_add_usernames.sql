-- Usernames (added 2026-12-01 at the owner's request): an optional name a member may log in with instead of their
-- email address or phone number, set on My account. 3 to 30 letters, digits, dots, hyphens and underscores, with at
-- least one letter (so it is never taken for a phone number) and no "@" (so never for an address). Kept as typed;
-- unique whatever the case (accounts.check_username).
--
-- Safe to run more than once. Apply with:
--   psql -d bibleandbeyond -v ON_ERROR_STOP=1 -f database/migrations/082_add_usernames.sql

ALTER TABLE users ADD COLUMN IF NOT EXISTS username TEXT;

CREATE UNIQUE INDEX IF NOT EXISTS users_username_unique ON users (lower(username));
