-- When a connected account's person was added to Planning Center (People's created_at), shown on Site users' Edit as
-- "Planning Center Setup Date" (the owner's request, 2026-12-22). Filled in by the Planning Center sync
-- (planning_center_details.keep_created_at); NULL until the next one, and for an account that is not connected.
-- Safe to run more than once.

ALTER TABLE users ADD COLUMN IF NOT EXISTS planning_center_created_at TIMESTAMPTZ;
