-- Membership from Planning Center People (planning_center_sync.py; 2026-12-16, the owner's request): the person's
-- "membership" as the church writes it there (free text, such as "Member" or "Regular Attender"). Copied in by the
-- Planning Center sync, overwritten when it changes there, and shown only to administrators on Site users (never on
-- My account). Kept encrypted like the birthday and address (pii.py, "pii1:..."); NULL when Planning Center has none.
-- Safe to run twice.
ALTER TABLE users ADD COLUMN IF NOT EXISTS planning_center_membership TEXT;
