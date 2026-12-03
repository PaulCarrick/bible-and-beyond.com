-- The chapters of YouVersion Bibles read on the site (youversion_reader.py, added 2026-12-03): fetched from the
-- YouVersion Platform two at a time as readers scroll, and kept here for every reader, ENCRYPTED (AES-256-GCM
-- with PII_ENCRYPTION_KEY, the key of the addresses and phone numbers), the owner's rule for kept Bible text. A chapter is fetched again
-- after 30 days; the rows of a Bible no longer licensed to the app are deleted. Never searched, never sent to an
-- AI, never shipped in the containers' data (make-public-data.sh). Not in schema.sql.
CREATE TABLE IF NOT EXISTS youversion_chapters (
  bible_id INTEGER NOT NULL,
  book_number INTEGER NOT NULL,
  chapter INTEGER NOT NULL,
  sealed TEXT NOT NULL,
  fetched_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (bible_id, book_number, chapter)
);
