-- Verse cards of a range of verses and in YouVersion Bibles (custom_cards.py, saved_cards.py; added 2026-12-04 at
-- the owner's request). end_verse is the last verse of a range (NULL: one verse); copyright is the Bible's copyright
-- line drawn on the card (a YouVersion Bible's; '' for the site's own). The words of a YouVersion card are not kept
-- (words is ''), only its picture; they are fetched again when it is sent.
ALTER TABLE saved_cards ADD COLUMN IF NOT EXISTS end_verse INTEGER;
ALTER TABLE saved_cards ADD COLUMN IF NOT EXISTS copyright TEXT NOT NULL DEFAULT '';
DROP INDEX IF EXISTS saved_cards_one_of_each;
CREATE UNIQUE INDEX IF NOT EXISTS saved_cards_one_of_each
  ON saved_cards (user_id, translation, book, chapter, verse, coalesce(end_verse, verse), background_id, md5(coalesce(message_html, '')));
