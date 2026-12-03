-- An audio book for an Other book or a commentary (added 2026-12-03 at the owner's request): an MP3 or WAV uploaded
-- with the text (or later on its Edit page), kept in the audio books folder as book-<id>.mp3 or commentary-<id>.wav
-- and so on (audio_books.py), never in a database. The site shows "Play audio book" beside its Read button.
ALTER TABLE devotionals ADD COLUMN IF NOT EXISTS audio_file_name TEXT;
ALTER TABLE devotionals ADD COLUMN IF NOT EXISTS audio_media_type TEXT;
ALTER TABLE devotionals ADD COLUMN IF NOT EXISTS audio_file_size BIGINT;
ALTER TABLE devotionals ADD COLUMN IF NOT EXISTS audio_version INTEGER NOT NULL DEFAULT 0;
ALTER TABLE commentaries ADD COLUMN IF NOT EXISTS audio_file_name TEXT;
ALTER TABLE commentaries ADD COLUMN IF NOT EXISTS audio_media_type TEXT;
ALTER TABLE commentaries ADD COLUMN IF NOT EXISTS audio_file_size BIGINT;
ALTER TABLE commentaries ADD COLUMN IF NOT EXISTS audio_version INTEGER NOT NULL DEFAULT 0;
