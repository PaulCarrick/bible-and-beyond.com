-- Teams (2026-12-18, the owner's request: "almost identical to groups (syncs, etc) but the planning center side will
-- be teams"). A team is a row of member_groups with kind 'team', so it has everything a group has (members, sends,
-- schedules, notes, notices); the Planning Center side is a Services team instead of a Groups group.
--
-- member_groups.kind: 'group' (every group made before) or 'team'.
-- member_groups.planning_center_team_id: the Planning Center Services team a team was imported from (unique), as
--   planning_center_group_id is for groups; made_from_planning_center marks those the import made.
-- member_groups.linked_planning_center_team_id: the Planning Center team a team made on the site is linked to on
--   Change the team (a drop-down; never by name, the owner's rule); NULL for none.
-- group_members.planning_center_leader: a team leader in Planning Center (shown beside the member; the team's own
--   leader on the site is still its one Drupal leader).
-- team_positions: a team's positions. Those with a planning_center_position_id come from Planning Center and are
--   kept in step by the import (read only on the site); the others are the site's own.
-- team_member_positions: the positions of a member on a team (the multi-select on the team's page).
--   from_planning_center: put there by the import or Sync Team.
-- team_position_removals: a position taken off an account on the site. The import and Sync Team never put it back.
--
-- Safe to run more than once.

ALTER TABLE member_groups ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT 'group';
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'member_groups_kind_check') THEN
    ALTER TABLE member_groups ADD CONSTRAINT member_groups_kind_check CHECK (kind IN ('group', 'team'));
  END IF;
END $$;
ALTER TABLE member_groups ADD COLUMN IF NOT EXISTS planning_center_team_id TEXT;
ALTER TABLE member_groups ADD COLUMN IF NOT EXISTS linked_planning_center_team_id TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS member_groups_planning_center_team ON member_groups (planning_center_team_id)
  WHERE planning_center_team_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS member_groups_kind ON member_groups (kind);

ALTER TABLE group_members ADD COLUMN IF NOT EXISTS planning_center_leader BOOLEAN NOT NULL DEFAULT false;

CREATE TABLE IF NOT EXISTS team_positions (
  id SERIAL PRIMARY KEY,
  group_id INTEGER NOT NULL REFERENCES member_groups (id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  planning_center_position_id TEXT,
  sequence INTEGER NOT NULL DEFAULT 0,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS team_positions_planning_center ON team_positions (group_id, planning_center_position_id)
  WHERE planning_center_position_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS team_positions_group ON team_positions (group_id);

CREATE TABLE IF NOT EXISTS team_member_positions (
  member_id INTEGER NOT NULL REFERENCES group_members (id) ON DELETE CASCADE,
  position_id INTEGER NOT NULL REFERENCES team_positions (id) ON DELETE CASCADE,
  from_planning_center BOOLEAN NOT NULL DEFAULT false,
  added_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (member_id, position_id)
);
CREATE INDEX IF NOT EXISTS team_member_positions_position ON team_member_positions (position_id);

CREATE TABLE IF NOT EXISTS team_position_removals (
  position_id INTEGER NOT NULL REFERENCES team_positions (id) ON DELETE CASCADE,
  user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
  removed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (position_id, user_id)
);
