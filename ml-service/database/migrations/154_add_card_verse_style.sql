-- How the verse of a saved card is written (card_text.VerseStyle; added 2026-12-22 at the owner's request). Its font is
-- the face column (migration 099), which now takes the names of the card editor's fonts, so "plain" becomes "sans".
-- Every card before was bold, white and as large as fits.
ALTER TABLE saved_cards ADD COLUMN IF NOT EXISTS bold BOOLEAN NOT NULL DEFAULT true;
ALTER TABLE saved_cards ADD COLUMN IF NOT EXISTS italic BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE saved_cards ADD COLUMN IF NOT EXISTS size TEXT NOT NULL DEFAULT 'automatic';
ALTER TABLE saved_cards ADD COLUMN IF NOT EXISTS color TEXT NOT NULL DEFAULT '#ffffff';
UPDATE saved_cards SET face = 'sans' WHERE face = 'plain';
