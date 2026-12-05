-- Log in with Planning Center (planning_center_login.py; 2026-12-05). An account is connected to one person in one
-- Planning Center organization (the "sub" and "organization_id" Planning Center's sign-in gives): set by the member
-- (Connect on My account, after logging in the usual way) or by an administrator's Import from Planning Center.
-- Never matched by email address. Safe to run twice.
ALTER TABLE users ADD COLUMN IF NOT EXISTS planning_center_person_id TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS planning_center_org_id TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS users_planning_center_person
  ON users (planning_center_org_id, planning_center_person_id) WHERE planning_center_person_id IS NOT NULL;

-- A sign-in on its way to Planning Center and back: only the hash of its state is kept, with the PKCE verifier,
-- for ten minutes at most.
CREATE TABLE IF NOT EXISTS planning_center_logins (
  state_hash TEXT PRIMARY KEY,
  verifier TEXT NOT NULL,
  purpose TEXT NOT NULL CHECK (purpose IN ('login', 'connect')),
  user_id INTEGER REFERENCES users (id) ON DELETE CASCADE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
