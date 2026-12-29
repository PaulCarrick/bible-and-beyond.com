-- "Send it to" on a scheduled group email (2026-12-29, the owner's request): the members it leaves out
-- (group_members ids). Those left out are kept, not those chosen, so someone who joins the group later gets it too.
--
-- Safe to run more than once. Apply with:
--   psql -d bibleandbeyond -v ON_ERROR_STOP=1 -f database/migrations/169_add_schedule_left_out_members.sql

ALTER TABLE group_schedules ADD COLUMN IF NOT EXISTS left_out_member_ids INTEGER[] NOT NULL DEFAULT '{}';
