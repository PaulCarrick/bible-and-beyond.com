-- Encrypted email addresses and phone numbers (added 2026-12-01 at the owner's request; pii.py). The columns keep
-- their names but hold ciphertext ("pii1:..."), written by the service; scripts/encrypt_pii.py converts the rows
-- that are still plain text (deploy.sh and the containers run it right after the migrations, in one transaction
-- that checks every value decrypts back before committing).
--
-- Exact matches (logging in, "already in use", STOP replies, a Drupal admin's own site account) use keyed
-- fingerprints kept beside them, *_lookup (HMAC-SHA256 hex, pii.email_lookup / phone_lookup). The unique rules move
-- from the values (ciphertext differs every time, so they would mean nothing) to the fingerprints.
--
-- Not in schema.sql (like the other account tables). Safe to run more than once. Apply with:
--   psql -d bibleandbeyond -v ON_ERROR_STOP=1 -f database/migrations/083_encrypt_pii.sql

ALTER TABLE users ADD COLUMN IF NOT EXISTS email_lookup TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS phone_lookup TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS sms_number_lookup TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS login_phone_lookup TEXT;
ALTER TABLE group_members ADD COLUMN IF NOT EXISTS email_lookup TEXT;
ALTER TABLE member_groups ADD COLUMN IF NOT EXISTS owner_email_lookup TEXT;

ALTER TABLE users DROP CONSTRAINT IF EXISTS users_email_key;
DROP INDEX IF EXISTS users_login_phone;
DROP INDEX IF EXISTS users_sms_number_index;
DROP INDEX IF EXISTS group_members_one_address;

CREATE UNIQUE INDEX IF NOT EXISTS users_email_lookup ON users (email_lookup) WHERE email_lookup IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS users_login_phone_lookup ON users (login_phone_lookup) WHERE login_phone_lookup IS NOT NULL;
CREATE INDEX IF NOT EXISTS users_sms_number_lookup ON users (sms_number_lookup) WHERE sms_number_lookup IS NOT NULL;
CREATE INDEX IF NOT EXISTS users_phone_lookup ON users (phone_lookup) WHERE phone_lookup IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS group_members_one_address_lookup ON group_members (group_id, email_lookup) WHERE email_lookup IS NOT NULL;
