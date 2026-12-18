-- Imported Planning Center schedule items tied to teams by id (2026-12-18, the owner's request, toward scheduled
-- tasks tied to teams). planning_center_schedule_items kept only the team and position names; it now keeps
-- Planning Center's team id and team position id as well, so an item can be joined to the site's teams through
-- member_groups.planning_center_team_id (imported teams) or linked_planning_center_team_id (site teams linked on
-- Change the team), never by name. Filled by every import; items imported before get them at their next import.
-- Safe to run more than once.

ALTER TABLE planning_center_schedule_items ADD COLUMN IF NOT EXISTS planning_center_team_id TEXT;
ALTER TABLE planning_center_schedule_items ADD COLUMN IF NOT EXISTS planning_center_position_id TEXT;
CREATE INDEX IF NOT EXISTS planning_center_schedule_items_by_team
  ON planning_center_schedule_items (planning_center_team_id, on_date);
