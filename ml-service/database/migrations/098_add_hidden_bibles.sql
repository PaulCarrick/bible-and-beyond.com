-- Bibles from outside the site (YouVersion, API.Bible) that the administrators chose to hide on the Bibles admin page
-- (outside_bibles.py; added 2026-12-04 at the owner's request). A hidden one is left out of every list on the public
-- site (the reader, the card maker, the verse popups, the Verse of the day, the verse a day, the search page).
CREATE TABLE IF NOT EXISTS hidden_bibles (
  code TEXT PRIMARY KEY,
  hidden_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  hidden_by TEXT NOT NULL DEFAULT ''
);
