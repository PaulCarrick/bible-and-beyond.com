-- The Planning Center sync does only what changed (2026-12-18, the owner's request: "in the sync whenever possible
-- only get the records from planning center that have changed"; planning_center_sync.py).
--
-- planning_center_sync_people: what the last sync saw of each person, as fingerprints only (SHA-256 of Planning
-- Center's record ids, change times and statuses; no names, addresses or numbers): their People record with its
-- emails, phones and addresses; their Services team member records; their groups with those groups' events. A person
-- whose fingerprints are as they were is skipped. NULL: not known, done again next time. Rows of people no longer in
-- Planning Center are deleted by the sync. Safe to run twice.
CREATE TABLE IF NOT EXISTS planning_center_sync_people (
  person_id TEXT PRIMARY KEY,
  user_id INTEGER REFERENCES users (id) ON DELETE CASCADE,
  people_key TEXT,
  services_key TEXT,
  groups_key TEXT,
  seen_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- When the last full sync (everyone, whatever changed) finished: one is done every week as a safety net.
ALTER TABLE planning_center_sync_state ADD COLUMN IF NOT EXISTS last_full_at TIMESTAMPTZ;
