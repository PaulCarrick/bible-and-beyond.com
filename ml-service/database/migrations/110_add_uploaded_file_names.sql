-- The file an uploaded commentary, devotional or Other resource was last read from (added 2026-12-07 at the owner's
-- request, with replacing it on the Edit page): its original name, its size and when it was uploaded, shown on the
-- Edit page. The file itself is not kept. NULL for texts loaded from their source or uploaded before this.
ALTER TABLE devotionals ADD COLUMN IF NOT EXISTS uploaded_file_name TEXT;
ALTER TABLE devotionals ADD COLUMN IF NOT EXISTS uploaded_file_size BIGINT;
ALTER TABLE devotionals ADD COLUMN IF NOT EXISTS uploaded_at TIMESTAMPTZ;
ALTER TABLE commentaries ADD COLUMN IF NOT EXISTS uploaded_file_name TEXT;
ALTER TABLE commentaries ADD COLUMN IF NOT EXISTS uploaded_file_size BIGINT;
ALTER TABLE commentaries ADD COLUMN IF NOT EXISTS uploaded_at TIMESTAMPTZ;
