-- WAV files in the Christian media (added 2026-11-30 at the owner's request): a song's file may now be a WAV
-- (audio/wav), kept and played as uploaded, as well as an MP3 or an MP4. Spotify items keep their own kind.
--
-- Safe to run more than once.
--
-- Apply with:
--   psql -d bibleandbeyond -v ON_ERROR_STOP=1 -f database/migrations/080_allow_wav_music.sql

ALTER TABLE music_tracks DROP CONSTRAINT IF EXISTS music_tracks_media_type_check;
ALTER TABLE music_tracks ADD CONSTRAINT music_tracks_media_type_check
  CHECK (media_type IN ('audio/mpeg', 'audio/wav', 'video/mp4', 'spotify'));
