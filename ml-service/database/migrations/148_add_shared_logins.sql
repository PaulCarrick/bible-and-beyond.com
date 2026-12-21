-- 2026-12-21, the owner's request: two people may share one email address or cell phone (a husband and wife).
-- Only one account can log in with it. The other has shares_login set and logs in with its username (site_users.py,
-- planning_center_sync.py). It is kept apart from users.login, which is an administrator's own choice.
-- Not in schema.sql. Safe to run twice.

ALTER TABLE users ADD COLUMN IF NOT EXISTS shares_login BOOLEAN NOT NULL DEFAULT false;

-- An address or login phone is unique among the accounts that log in with it. The indexes keep the names migration
-- 083 gave them: 083 runs again at every deploy and must find them there, or it would make the old ones again.
DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_indexes
    WHERE schemaname = current_schema() AND indexname = 'users_email_lookup' AND indexdef LIKE '%shares_login%'
  ) THEN
    DROP INDEX IF EXISTS users_email_lookup;
    CREATE UNIQUE INDEX users_email_lookup ON users (email_lookup)
      WHERE email_lookup IS NOT NULL AND NOT shares_login;
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_indexes
    WHERE schemaname = current_schema() AND indexname = 'users_login_phone_lookup' AND indexdef LIKE '%shares_login%'
  ) THEN
    DROP INDEX IF EXISTS users_login_phone_lookup;
    CREATE UNIQUE INDEX users_login_phone_lookup ON users (login_phone_lookup)
      WHERE login_phone_lookup IS NOT NULL AND NOT shares_login;
  END IF;
END
$$;

-- Finding every account with an address or phone, the sharing ones too.
CREATE INDEX IF NOT EXISTS users_email_lookup_all ON users (email_lookup) WHERE email_lookup IS NOT NULL;
CREATE INDEX IF NOT EXISTS users_login_phone_lookup_all ON users (login_phone_lookup) WHERE login_phone_lookup IS NOT NULL;

-- Someone with no email address and no cell phone may have an account too: it logs in with its username (the same
-- request, the same day). Migration 051 made this check with the first two only.
ALTER TABLE users DROP CONSTRAINT IF EXISTS users_email_or_phone;
ALTER TABLE users ADD CONSTRAINT users_email_or_phone
  CHECK (email IS NOT NULL OR login_phone IS NOT NULL OR username IS NOT NULL);
