-- Birthday, anniversary and postal address from Planning Center People (planning_center_sync.py; 2026-12-05, the
-- owner's request). Copied in by the Planning Center sync, overwritten at each sync (Planning Center is where they are
-- changed; the site only shows them, on My account and on the Site users Edit page). Personal, so kept encrypted like
-- the email addresses and phones (pii.py, "pii1:..."): birthday and anniversary as an ISO date (2026-12-05), the
-- address as JSON ({street_line_1, street_line_2, city, state, zip, country_code}). NULL when Planning Center has
-- none. planning_center_details_at: when the sync last copied them. Safe to run twice.
ALTER TABLE users ADD COLUMN IF NOT EXISTS birthday TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS anniversary TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS postal_address TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS planning_center_details_at TIMESTAMPTZ;
