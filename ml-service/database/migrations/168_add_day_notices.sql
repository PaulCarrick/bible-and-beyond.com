-- The notices of a member's own day (day_notices.py, 2026-12-28, the owner's request): a yellow one for each appointment
-- and scheduled task they have today. The notices themselves are made from the member's schedule each time they are
-- asked for and never kept; this only records which ones the member has seen, so that each is in the banner once, like
-- the administrators' messages. item_key names the item ("task-12"; an appointment's holds its time, so one moved to
-- another time today is told again). A member's rows of earlier days are deleted as new ones are added.
--
-- Safe to run more than once. Apply with:
--   psql -d bibleandbeyond -v ON_ERROR_STOP=1 -f database/migrations/168_add_day_notices.sql

CREATE TABLE IF NOT EXISTS day_notices_seen (
  user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
  on_date DATE NOT NULL,
  item_key TEXT NOT NULL,
  seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (user_id, on_date, item_key)
);
