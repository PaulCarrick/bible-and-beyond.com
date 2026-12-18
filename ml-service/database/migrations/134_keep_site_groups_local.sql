-- Groups made on the site stay the site's own (2026-12-18, the owner's request, after the first sync turned his
-- Elders and Deacons groups into Planning Center groups because Planning Center has groups with the same names:
-- "I might want to change members on FSB without changing planning center. So, I need access to the local as well
-- as the planning center").
--
-- member_groups.made_from_planning_center: true for a group the import made from a Planning Center group. The first
-- time this runs, a group tied to Planning Center only because its name was the same (planning_center_group_id set,
-- but made on the site, so led by a person rather than by "Planning Center", uid 0) is turned back into a site group
-- of its own, linked to nothing (the owner, the same day: "don't assume because something has the same name that it
-- is linked"; link it on Change the group if wanted). The next sync makes the Planning Center group's own copy. Its
-- members, those added from Planning Center included, are kept.
--
-- group_member_removals: an account taken off a group on the site. The import and Sync Group never put it back
-- (so a member can be taken off here without changing Planning Center); adding them again by hand clears it.
--
-- Safe to run more than once.

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_name = 'member_groups' AND column_name = 'made_from_planning_center'
  ) THEN
    ALTER TABLE member_groups ADD COLUMN made_from_planning_center BOOLEAN NOT NULL DEFAULT false;
    UPDATE member_groups SET made_from_planning_center = true
    WHERE planning_center_group_id IS NOT NULL AND owner_uid = 0;
    UPDATE member_groups SET planning_center_group_id = NULL
    WHERE planning_center_group_id IS NOT NULL AND NOT made_from_planning_center;
  END IF;
END $$;

CREATE TABLE IF NOT EXISTS group_member_removals (
  group_id INTEGER NOT NULL REFERENCES member_groups (id) ON DELETE CASCADE,
  user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
  removed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (group_id, user_id)
);
