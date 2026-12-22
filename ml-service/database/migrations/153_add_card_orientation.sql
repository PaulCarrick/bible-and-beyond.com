-- The shape of a saved verse card (custom_cards.py; added 2026-12-22 at the owner's request): "portrait" (as every card
-- was before) or "landscape" (message_cards.ORIENTATIONS). Like the font, it is not part of what makes a card one of
-- its kind: the same verse, background and message kept again in the other shape replaces the first.
ALTER TABLE saved_cards ADD COLUMN IF NOT EXISTS orientation TEXT NOT NULL DEFAULT 'portrait';
