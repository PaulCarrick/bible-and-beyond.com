-- The songs of each Planning Center plan, in the plan's order (added 2026-12-21 at the owner's request: a member
-- scheduled on a date sees that date's plan songs from My schedule, "in the exact same way" as Team songs). Kept by
-- planning_center_songs.sync_plan_files for the last few and next few plans of each service type, and read again
-- from Planning Center when a member opens a plan's songs (team_songs.plan_library). Only titles and Planning
-- Center's ids; nothing is written to Planning Center.
--
-- Safe to run more than once. The first time it also clears planning_center_plans_read, so the next Sync songs
-- reads the recent plans already passed once more and keeps their songs.

DO $$
BEGIN
  IF to_regclass('public.planning_center_plan_songs') IS NULL THEN
    CREATE TABLE planning_center_plan_songs (
      id SERIAL PRIMARY KEY,
      plan_id TEXT NOT NULL,
      service_type_id TEXT NOT NULL DEFAULT '',
      service_type TEXT NOT NULL DEFAULT '',
      plan_date DATE,
      position INTEGER NOT NULL,
      item_title TEXT NOT NULL DEFAULT '',
      song_id TEXT NOT NULL DEFAULT '',
      arrangement_id TEXT NOT NULL DEFAULT '',
      read_at TIMESTAMPTZ NOT NULL DEFAULT now(),
      UNIQUE (plan_id, position)
    );
    DELETE FROM planning_center_plans_read;
  END IF;
END
$$;
