-- The Login flag (added 2026-12-03): set by an administrator on the Drupal Site users form, never shown to the
-- member. While it is false the account cannot log in (accounts.log_in refuses it after a right password), its
-- sessions end and no reset link is sent; everything else (emails, texts, its data) carries on. True for every
-- account, old and new. Not in schema.sql, like the other account columns.
ALTER TABLE users ADD COLUMN IF NOT EXISTS login BOOLEAN NOT NULL DEFAULT true;
