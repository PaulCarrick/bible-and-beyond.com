-- Connecting (added 2026-12-04 at the owner's request: "a list of places that they can get help or connect with",
-- and an AI-driven search for mainstream Protestant churches near a place). connecting.py, church_finder.py.
--
-- connecting_items: the places on the public Connecting page, set on the Drupal "Connecting" page. Each has a name,
-- a description written in the admin editor (kept as cleaned HTML, with a plain-text copy), an http(s) link, its
-- place in the list (position, from 1) and whether visitors see it (is_shown).
--
-- ai_search_cache may also keep the church finder's answers (kind 'churches'), keyed by a SHA-256 of the normalised
-- place, never the place itself.
--
-- Not in schema.sql; make-public-data.sh leaves the rows out (each site has its own). Safe to run more than once.
--
-- Apply with:
--   psql -d bibleandbeyond -v ON_ERROR_STOP=1 -f database/migrations/100_add_connecting.sql

CREATE TABLE IF NOT EXISTS connecting_items (
  id SERIAL PRIMARY KEY,
  name TEXT NOT NULL,
  description_html TEXT NOT NULL DEFAULT '',
  description_text TEXT NOT NULL DEFAULT '',
  address TEXT NOT NULL,
  position INTEGER NOT NULL DEFAULT 1,
  is_shown BOOLEAN NOT NULL DEFAULT true,
  created_by TEXT NOT NULL DEFAULT '',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS connecting_items_position ON connecting_items (position, id);

ALTER TABLE ai_search_cache DROP CONSTRAINT IF EXISTS ai_search_cache_kind_check;
ALTER TABLE ai_search_cache ADD CONSTRAINT ai_search_cache_kind_check CHECK (kind IN ('verses', 'embedding', 'churches'));
