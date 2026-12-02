-- A verse a day from part of the Bible (the owner's request, 2026-12-02): the books a member's verses come from,
-- 1 to 66 for the whole Bible (the default, so every member's verses are unchanged).
ALTER TABLE verse_subscriptions ADD COLUMN IF NOT EXISTS book_start SMALLINT NOT NULL DEFAULT 1;
ALTER TABLE verse_subscriptions ADD COLUMN IF NOT EXISTS book_end SMALLINT NOT NULL DEFAULT 66;
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'verse_subscriptions_book_range') THEN
    ALTER TABLE verse_subscriptions ADD CONSTRAINT verse_subscriptions_book_range
      CHECK (book_start BETWEEN 1 AND 66 AND book_end BETWEEN book_start AND 66);
  END IF;
END $$;
