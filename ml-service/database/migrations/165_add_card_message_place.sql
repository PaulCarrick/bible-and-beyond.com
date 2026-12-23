-- "Retain verse" on Make your own card (custom_cards.py; added 2026-12-23 at the owner's request): where a member's own
-- message stands when the card keeps its verse too, "above" (at the top of the card) or "below" (at its foot) the verse (message_cards.MESSAGE_PLACES). NULL,
-- as every card was before: a card with a message has nothing of the verse. Like the shape, it is not part of what
-- makes a saved card one of its kind. The verse's words are not kept with the message: they are looked up again when
-- the card is sent.
--
-- Safe to run more than once. Apply with:
--   psql -d bibleandbeyond -v ON_ERROR_STOP=1 -f database/migrations/165_add_card_message_place.sql

ALTER TABLE saved_cards ADD COLUMN IF NOT EXISTS message_place TEXT;
ALTER TABLE scheduled_cards ADD COLUMN IF NOT EXISTS message_place TEXT;
