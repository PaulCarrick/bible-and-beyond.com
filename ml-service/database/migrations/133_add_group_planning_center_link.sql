-- A site group linked to a Planning Center group (2026-12-18, the owner's request: "Optionally associate a FSB
-- group with a planning center group ... a single select drop-down ... No association by default").
--
-- member_groups.linked_planning_center_group_id: the Planning Center group id (as in planning_center_group_id of
-- the group imported from it) a group made on the site is linked to; NULL for none. Kept as Planning Center's id,
-- not the imported group's row, so the link survives that group being deleted and imported again. Groups
-- imported from Planning Center have none (they are that group already).
--
-- Safe to run more than once.

ALTER TABLE member_groups ADD COLUMN IF NOT EXISTS linked_planning_center_group_id TEXT;
