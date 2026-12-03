-- Group notices and notes on group members (added 2026-12-03 at the owner's request).
--
-- A notice is a member message (member_messages, the banner on the Welcome page) sent to every member of a group
-- who has a site account; it is recorded in the group's Sent table as kind 'notice' (emailed holds how many
-- accounts it was left for).
--
-- group_member_notes: the leader's notes on one member of one group (per person per group: the same account in
-- another group has other notes), dated entries added one at a time, often while on a call with them.

ALTER TABLE group_messages DROP CONSTRAINT IF EXISTS group_messages_kind_check;
ALTER TABLE group_messages ADD CONSTRAINT group_messages_kind_check CHECK (kind IN ('message', 'verse', 'picture', 'notice'));

CREATE TABLE IF NOT EXISTS group_member_notes (
  id SERIAL PRIMARY KEY,
  member_id INTEGER NOT NULL REFERENCES group_members (id) ON DELETE CASCADE,
  text TEXT NOT NULL,
  written_by TEXT NOT NULL DEFAULT '',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS group_member_notes_member ON group_member_notes (member_id, created_at DESC);
