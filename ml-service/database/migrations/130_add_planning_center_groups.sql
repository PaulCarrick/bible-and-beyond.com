-- Groups imported from Planning Center (2026-12-18, the owner's request: "add importing groups from planning
-- center ... add it to the sync and add a button in groups that says import from planning center";
-- planning_center_groups.py).
--
-- member_groups.planning_center_group_id: the Planning Center group a site group was made from (or matched to by
-- its name), so importing again updates it instead of making another. NULL for groups made on the site.
-- group_members.from_planning_center: the member was added by the import, so the import takes them off again when
-- they leave the group in Planning Center. Members added by hand are never taken off by it.
--
-- Safe to run more than once.

ALTER TABLE member_groups ADD COLUMN IF NOT EXISTS planning_center_group_id TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS member_groups_planning_center
  ON member_groups (planning_center_group_id) WHERE planning_center_group_id IS NOT NULL;

ALTER TABLE group_members ADD COLUMN IF NOT EXISTS from_planning_center BOOLEAN NOT NULL DEFAULT false;
