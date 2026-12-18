-- The service type of a team imported from Planning Center (2026-12-18, the owner's request: Planning Center has two
-- teams named Communion and two named Pulpit, in different service types, and the site listed each name twice).
-- member_groups.planning_center_service_type: the name of the Planning Center service type (or types, joined with
-- ", ", for a team shared by several) of the team a site team was imported from; '' for none or not known yet. The
-- import fills it in at each sync. The lists and drop-downs show it after the team's name, "Communion (Sunday
-- Service)". The team's own name is unchanged.
--
-- Safe to run more than once.

ALTER TABLE member_groups ADD COLUMN IF NOT EXISTS planning_center_service_type TEXT NOT NULL DEFAULT '';
