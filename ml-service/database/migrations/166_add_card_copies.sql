-- "Save a Copy" when editing a saved verse card (saved_cards.py; added 2026-12-23 at the owner's request): is_copy is
-- true for a card made with it. A copy is a card of its own even when it is the same as its original, so the rule of
-- one card for each verse, background and message leaves copies out.
--
-- Safe to run more than once. Apply with:
--   psql -d bibleandbeyond -v ON_ERROR_STOP=1 -f database/migrations/166_add_card_copies.sql

ALTER TABLE saved_cards ADD COLUMN IF NOT EXISTS is_copy BOOLEAN NOT NULL DEFAULT false;
DROP INDEX IF EXISTS saved_cards_one_of_each;
CREATE UNIQUE INDEX saved_cards_one_of_each
  ON saved_cards (user_id, translation, book, chapter, verse, coalesce(end_verse, verse), background_id, md5(coalesce(message_html, '')))
  WHERE NOT is_copy;
