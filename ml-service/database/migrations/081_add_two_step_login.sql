-- Two-step login (added 2026-12-01 at the owner's request). Off for every account to start: a member turns it on
-- with the "Two-step login" checkbox on My account (users.two_step). With it on, a right password does not log
-- them in at once: they choose email or text, a link is sent, and the browser that is waiting is logged in once
-- the link is opened and confirmed on any device (two_step.py).
--
-- two_step_logins: one per login waiting for its link. wait_hash is the SHA-256 of the token in the waiting
-- browser's cookie, link_hash that of the token in the link sent (NULL until one is sent). Neither token is kept.
-- trusted_devices: "Remember this device": the SHA-256 of a token in a year-long cookie; that browser is not asked
-- again until it expires, the password is changed or reset, or two-step login is turned off.
--
-- Not in schema.sql (like the other account tables). Safe to run more than once. Apply with:
--   psql -d bibleandbeyond -v ON_ERROR_STOP=1 -f database/migrations/081_add_two_step_login.sql

ALTER TABLE users ADD COLUMN IF NOT EXISTS two_step BOOLEAN NOT NULL DEFAULT false;

CREATE TABLE IF NOT EXISTS two_step_logins (
  id BIGSERIAL PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
  wait_hash TEXT NOT NULL UNIQUE,
  link_hash TEXT UNIQUE,
  way TEXT CHECK (way IN ('email', 'sms')),
  remember BOOLEAN NOT NULL DEFAULT false,
  sends INTEGER NOT NULL DEFAULT 0,
  sent_at TIMESTAMPTZ,
  confirmed_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  expires_at TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS two_step_logins_user ON two_step_logins (user_id);

CREATE TABLE IF NOT EXISTS trusted_devices (
  token_hash TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  expires_at TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS trusted_devices_user ON trusted_devices (user_id);
