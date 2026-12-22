-- Where the words of a saved verse card stand (message_cards.POSITIONS; added 2026-12-22 at the owner's request): "top",
-- "middle" (as every card was before) or "bottom".
ALTER TABLE saved_cards ADD COLUMN IF NOT EXISTS position TEXT NOT NULL DEFAULT 'middle';
