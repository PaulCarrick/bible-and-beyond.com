-- The font a saved verse card was drawn in (custom_cards.py; added 2026-12-04 at the owner's request): "script" (Dancing
-- Script, the one every card had before), "serif" or "plain" (message_cards.FACES).
ALTER TABLE saved_cards ADD COLUMN IF NOT EXISTS face TEXT NOT NULL DEFAULT 'script';
-- And how its words are lined up: "center" (as every card had before), "left" or "right" (message_cards.ALIGNMENTS).
ALTER TABLE saved_cards ADD COLUMN IF NOT EXISTS align TEXT NOT NULL DEFAULT 'center';
