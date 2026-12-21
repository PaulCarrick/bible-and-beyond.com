-- Site addresses with their own branding (added 2026-12-21 at the owner's request). bible.orcas.church and
-- community.orcas.church are aliases of freestudy.bible: nginx redirects every request on them to freestudy.bible
-- with ?site=<marker> added, and the page keeps that marker in the address on every page. A visitor who comes that
-- way sees the brand's name, tagline, welcome paragraph, footer line and icons; freestudy.bible with no marker
-- looks as before. It is the same site: one login, one database. See site_brands.py.
--
--   marker          the word in ?site= (lower case letters, digits and hyphens), never changed once made
--   addresses       the addresses that redirect here, for the administrators to read (nginx is what redirects)
--   title           the name in the header, the tab and the welcome page (required)
--   tagline         the line under the name; NULL uses the site's own
--   welcome_html    the welcome paragraph; NULL uses the site's own with its name changed to this title
--   copyright_text  the footer line; NULL uses the site's own
--
-- The icons are files in data/site-icons/brands/<marker>/ (site_icons.py). Not in schema.sql. Safe to run twice.

CREATE TABLE IF NOT EXISTS site_brands (
  marker TEXT PRIMARY KEY CHECK (marker ~ '^[a-z0-9][a-z0-9-]{0,39}$'),
  addresses TEXT NOT NULL DEFAULT '',
  title TEXT NOT NULL,
  tagline TEXT,
  welcome_html TEXT,
  copyright_text TEXT,
  created_by TEXT NOT NULL DEFAULT '',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
