"""The Christian music section: songs with an MP3, WAV or MP4 file, a title, an author and the words.

The words can also be given as a PDF or a picture (a scan of the hymnal page, say), kept beside the song as
"<id>-words.pdf" (or .png, .jpg, .webp, .gif); the music page then shows that file below the typed words,
which stay for the search.

The files are kept in the music folder set on the Drupal Site settings screen (service_settings
"music_folder"; ml-service/data/music until it is set), named after the song's id ("amazing-grace.mp4"), and
never in the database; the music_tracks table (migration 023) holds the rest. The site serves the files
itself (GET /music/{id}/file), so the folder can be moved, for example to a bigger volume, by copying the
files there and changing the setting: no server configuration names it.

The Drupal "Christian music" page manages the songs through scripts/manage_music.py: upload (a new song is
hidden until published; uploading again with the same id replaces its file and details and keeps its
state), change the details, publish, hide and delete (which removes the file too).

A Spotify item (migration 060, added 2026-11-19 at the owner's request) has no file: a Spotify link instead
(add_spotify), kept as its kind and id ("playlist/37i9dQZF1DX..."), which the music page shows with Spotify's own
embedded player (full tracks for a visitor signed in to Spotify in that browser, 30-second previews otherwise). It has
a title, author, words and keywords like a song, is found by the search and is published or hidden the same way, but
it is never in a playlist (the site cannot tell when Spotify's player ends a track).
"""

import os
import re
import shutil
from pathlib import Path

from commentaries import HEADLINE_OPTIONS
from search import connect, parse_terms
from service_settings import get_setting

MAX_FILE_BYTES = 1024 * 1024 * 1024  # 1 GB: a recorded talk on video runs to 600 MB
TITLE_LIMIT = 200
AUTHOR_LIMIT = 200
# Keywords: words the search also finds a song by, typed on the Drupal song form (migration 032).
KEYWORDS_LIMIT = 500
# Characters of words: a song's, or a sermon's transcript (the owner's Road to Recovery sermons run to 34,000).
LYRICS_LIMIT = 100_000
# The words from the admin's editor (2026-12-08, the owner's request), as HTML: room for the formatting around
# LYRICS_LIMIT characters of words.
LYRICS_HTML_LIMIT = 500_000
ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{1,48}[a-z0-9]$")
# WAV (added 2026-11-30 at the owner's request) is kept and played as uploaded: every current browser plays it, but
# it is about ten times the size of an MP3 (about 10 MB a minute).
MEDIA_TYPES = {".mp3": "audio/mpeg", ".wav": "audio/wav", ".mp4": "video/mp4"}
MAX_WORDS_BYTES = 1024 * 1024 * 1024
# The words file: a PDF or a picture (no SVG: it can carry scripts). .jpeg is kept as .jpg.
WORDS_TYPES = {
  ".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
  ".webp": "image/webp", ".gif": "image/gif",
}
CONTROL_CHARACTERS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
SPOTIFY = "spotify"
SPOTIFY_KINDS = ("track", "album", "playlist", "episode", "show", "artist")
# A Spotify link as copied from its Share menu (https://open.spotify.com/intl-de/playlist/<id>?si=...), or a Spotify
# URI (spotify:playlist:<id>). Ids are 22 letters and digits.
SPOTIFY_ADDRESS = re.compile(
  r"^https?://open\.spotify\.com/(?:intl-[a-z]{2}(?:-[a-z]{2})?/)?(?:embed/)?(" + "|".join(SPOTIFY_KINDS) + r")/([A-Za-z0-9]{22})(?:[/?#].*)?$"
)
SPOTIFY_URI = re.compile(r"^spotify:(" + "|".join(SPOTIFY_KINDS) + r"):([A-Za-z0-9]{22})$")


class MusicProblem(Exception):
  """A song cannot be saved or changed; the text says why and is fit to show the administrator."""


def music_folder() -> Path:
  return Path(get_setting("music_folder"))


def file_path(file_name: str) -> Path:
  return music_folder() / file_name


def check_file(path: Path, original_name: str) -> str:
  """The media type of an uploaded file, after checking it is a real MP3, WAV or MP4 of a size the site takes."""
  extension = Path(original_name).suffix.lower()
  if extension not in MEDIA_TYPES:
    raise MusicProblem("The file must be an MP3 (.mp3), a WAV (.wav) or an MP4 (.mp4).")
  size = path.stat().st_size
  if size == 0:
    raise MusicProblem("The file is empty.")
  if size > MAX_FILE_BYTES:
    raise MusicProblem(f"The file is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB.")
  with open(path, "rb") as file:
    start = file.read(12)
  if extension == ".mp3":
    # An ID3 tag, or straight into an MPEG audio frame (eleven bits set).
    looks_right = start[:3] == b"ID3" or (len(start) >= 2 and start[0] == 0xFF and start[1] & 0xE0 == 0xE0)
  elif extension == ".wav":
    # A RIFF file of the WAVE kind (RF64 for one over 4 GB, which the size limit rules out anyway).
    looks_right = start[:4] in (b"RIFF", b"RF64") and start[8:12] == b"WAVE"
  else:
    looks_right = start[4:8] == b"ftyp"
  if not looks_right:
    raise MusicProblem(f"The file is not a real {extension[1:].upper()} file (its contents do not match its name).")
  return MEDIA_TYPES[extension]


def check_words_file(path: Path, original_name: str) -> tuple[str, str]:
  """(media type, extension) of a words file, after checking it is a real PDF or picture of a size the site takes."""
  extension = Path(original_name).suffix.lower()
  if extension not in WORDS_TYPES:
    raise MusicProblem("The words file must be a PDF (.pdf) or a picture (.png, .jpg, .webp or .gif).")
  size = path.stat().st_size
  if size == 0:
    raise MusicProblem("The words file is empty.")
  if size > MAX_WORDS_BYTES:
    raise MusicProblem(f"The words file is larger than {MAX_WORDS_BYTES // (1024 * 1024)} MB.")
  with open(path, "rb") as file:
    start = file.read(12)
  looks_right = {
    ".pdf": start.startswith(b"%PDF-"),
    ".png": start.startswith(b"\x89PNG\r\n\x1a\n"),
    ".jpg": start.startswith(b"\xff\xd8\xff"),
    ".jpeg": start.startswith(b"\xff\xd8\xff"),
    ".webp": start[:4] == b"RIFF" and start[8:12] == b"WEBP",
    ".gif": start[:6] in (b"GIF87a", b"GIF89a"),
  }[extension]
  if not looks_right:
    raise MusicProblem(f"The words file is not a real {extension[1:].upper()} file (its contents do not match its name).")
  return WORDS_TYPES[extension], ".jpg" if extension == ".jpeg" else extension


def _store(path: Path, file_name: str) -> None:
  """Copies a file into the music folder under a temporary name, then renames it, so a failed copy never
  leaves half a file in place."""
  folder = music_folder()
  try:
    folder.mkdir(parents=True, exist_ok=True)
    temporary = folder / f".{file_name}.new"
    shutil.copyfile(path, temporary)
    os.chmod(temporary, 0o644)
    os.replace(temporary, folder / file_name)
  except OSError as error:
    raise MusicProblem(f"The file could not be saved in the music folder ({folder}): {error.strerror}.") from error


def check_spotify_link(value) -> str:
  """A Spotify link or URI as "kind/id" ("playlist/37i9dQZF1DXcBWIGoYBM5M"); raises MusicProblem for anything else."""
  value = str(value or "").strip()
  match = SPOTIFY_ADDRESS.match(value) or SPOTIFY_URI.match(value)
  if not match:
    raise MusicProblem(
      "Paste a Spotify link to a song, album, playlist, podcast episode or show, or artist: in Spotify, Share, then "
      "Copy link (such as https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M)."
    )
  return f"{match.group(1)}/{match.group(2)}"


def spotify_embed_address(link: str) -> str:
  """Spotify's embedded player for a "kind/id" link."""
  return f"https://open.spotify.com/embed/{link}"


PARAGRAPH = re.compile(r"<p(?:\s[^>]*)?>(.*?)</p>", re.DOTALL)


def _is_empty_paragraph(inner: str) -> bool:
  """No words and no picture."""
  return "<img" not in inner and not re.sub(r"<br\s*/?>|&nbsp;|\u00a0|<[^>]+>", "", inner).strip()


def _lines_into_verses(html: str) -> str:
  """Song words typed in the editor have a paragraph for each line (Enter) and an empty paragraph between verses,
  which the site would show double spaced (each paragraph has space under it). When there is an empty paragraph,
  each run of paragraphs between empty ones becomes one verse, its lines joined with line breaks. Words with no
  empty paragraph (a paragraph a verse, as older words open in the editor) are left as they are."""
  pieces = PARAGRAPH.split(html)  # text between paragraphs, then each paragraph's inside, in turn
  if not any(_is_empty_paragraph(inner) for inner in pieces[1::2]):
    return html
  result = [pieces[0]]
  verse: list[str] = []

  def end_verse():
    if verse:
      result.append("<p>" + "<br>".join(verse) + "</p>")
      verse.clear()

  for index in range(1, len(pieces), 2):
    inner, after = pieces[index], pieces[index + 1]
    if _is_empty_paragraph(inner):
      end_verse()
    else:
      verse.append(inner.strip())
    if after.strip():  # something else (a heading, a list) between paragraphs ends the verse
      end_verse()
      result.append(after)
  end_verse()
  return "".join(result)


def clean_lyrics_html(html: str) -> tuple[str, str]:
  """The words from the admin's editor: (cleaned HTML, its plain text), both "" when it has no words.

  The editor may hold words imported from a document (headings, tables, the site's own pictures), so the cleaning
  keeps what a document keeps (document_import.LibraryCleaner) and the editor's fonts, sizes and colours."""
  from html import escape

  from contact import SITE_PATH, clean_message_html, message_to_text, safe_font_style
  from document_import import LIBRARY_TAGS, LibraryCleaner
  import editor_images

  class SongWordsCleaner(LibraryCleaner):
    allowed_tags = LIBRARY_TAGS | {"span"}

    def opening(self, tag, attributes):
      if tag == "img":  # One uploaded with the editor's Image button, or one from an imported document.
        return editor_images.image_tag(attributes) or super().opening(tag, attributes)
      if tag == "span":
        style = safe_font_style(attributes.get("style") or "")
        return f'<span style="{escape(style, quote=True)}">' if style else None
      if tag == "a" and SITE_PATH.match((attributes.get("href") or "").strip()):
        site = os.environ.get("SITE_URL", "https://freestudy.bible").rstrip("/")
        attributes = {**attributes, "href": site + attributes["href"].strip()}
      return super().opening(tag, attributes)

  html = str(html or "")
  if len(html) > LYRICS_HTML_LIMIT:
    raise MusicProblem("The words are too long, with their formatting.")
  cleaned = clean_message_html(CONTROL_CHARACTERS.sub("", html), SongWordsCleaner)
  cleaned = cleaned.replace("</b>", "</strong>").replace("</i>", "</em>")
  # A newline after a line break (as the editor sometimes keeps it) is not a line of its own.
  cleaned = re.sub(r"<br>\s+", "<br>", cleaned)
  cleaned = re.sub(r"<p>\s*(<br>\s*)*</p>", "", _lines_into_verses(cleaned)).strip()
  text = message_to_text(cleaned)
  if not text.strip() and "<img" not in cleaned:
    return "", ""
  return cleaned, text


def check_details(details: dict) -> dict:
  """The title, author, words and keywords as typed, cleaned; raises MusicProblem when one is wrong. keywords
  is None when not given, which keeps the song's keywords as they are. Words from the admin's editor come as
  details["lyrics_html"]: lyrics_html is then their cleaned HTML ("" for none) and lyrics their text; without it
  lyrics_html is None, which keeps the song's formatted words while its text is unchanged."""
  def one_line(value) -> str:
    return " ".join(str(value or "").split())

  title = one_line(details.get("title"))
  author = one_line(details.get("author"))
  lyrics_html = None
  if details.get("lyrics_html") is not None:
    lyrics_html, lyrics = clean_lyrics_html(details["lyrics_html"])
  else:
    lyrics = str(details.get("lyrics") or "")
  lyrics = CONTROL_CHARACTERS.sub("", lyrics).replace("\r\n", "\n").replace("\r", "\n")
  lyrics = re.sub(r"\n{3,}", "\n\n", "\n".join(line.rstrip() for line in lyrics.split("\n"))).strip()
  if not title:
    raise MusicProblem("Fill in the title.")
  if len(title) > TITLE_LIMIT:
    raise MusicProblem(f"The title can be at most {TITLE_LIMIT} characters.")
  if len(author) > AUTHOR_LIMIT:
    raise MusicProblem(f"The author can be at most {AUTHOR_LIMIT} characters.")
  if len(lyrics) > LYRICS_LIMIT:
    raise MusicProblem(f"The words can be at most {LYRICS_LIMIT:,} characters.")
  keywords = None if details.get("keywords") is None else one_line(details.get("keywords"))
  if keywords is not None and len(keywords) > KEYWORDS_LIMIT:
    raise MusicProblem(f"The keywords can be at most {KEYWORDS_LIMIT} characters.")
  return {"title": title, "author": author, "lyrics": lyrics, "keywords": keywords,
          "lyrics_html": None if lyrics_html is None else (lyrics_html or None), "has_lyrics_html": lyrics_html is not None}


def check_id(song_id: str) -> str:
  song_id = str(song_id or "").strip().lower()
  if not ID_PATTERN.match(song_id):
    raise MusicProblem("The id must be 3 to 50 lowercase letters, digits and hyphens, such as amazing-grace.")
  return song_id


COLUMNS = (
  "id, title, author, lyrics, file_name, media_type, file_size, is_published, created_at, updated_at, "
  "words_file_name, words_media_type, lyrics_html, keywords, spotify_link"
)


def _kind(media_type: str) -> str:
  return {"video/mp4": "video", SPOTIFY: SPOTIFY}.get(media_type, "audio")


def _describe(row, with_file_check: bool = False) -> dict:
  (song_id, title, author, lyrics, file_name, media_type, file_size, is_published, created_at, updated_at,
   words_file_name, words_media_type, lyrics_html, keywords, spotify_link) = row
  song = {
    "id": song_id,
    "title": title,
    "author": author,
    "lyrics": lyrics,
    # The words with their formatting, from a PDF or Word document (set_words_from_document); None otherwise.
    "lyrics_html": lyrics_html,
    "keywords": keywords,
    "media_type": media_type,
    "kind": _kind(media_type),
    "file_size": file_size,
    # A Spotify item: its "kind/id" and Spotify's embedded player; None for a song with a file.
    "spotify_link": spotify_link,
    "spotify_embed": spotify_embed_address(spotify_link) if spotify_link else None,
    "is_published": is_published,
    "created_at": created_at.isoformat(),
    "updated_at": updated_at.isoformat(),
    # Changes when a file is replaced, so the page can ask for the new one (the files are cached for a month).
    "version": int(updated_at.timestamp()),
    # The words as a file: "pdf" or "image", shown below the typed words; None when there is none.
    "words_kind": None if words_media_type is None else ("pdf" if words_media_type == "application/pdf" else "image"),
  }
  if with_file_check:
    song["file_name"] = file_name
    # A Spotify item has no file to miss.
    song["file_present"] = media_type == SPOTIFY or file_path(file_name).is_file()
    song["words_file_name"] = words_file_name
    song["words_file_present"] = words_file_name is not None and file_path(words_file_name).is_file()
  return song


def list_songs(published_only: bool = True) -> list[dict]:
  """The songs by title; for the admin page also the hidden ones, with whether each file is in the folder."""
  condition = "WHERE is_published" if published_only else ""
  with connect() as connection:
    rows = connection.execute(f"SELECT {COLUMNS} FROM music_tracks {condition} ORDER BY lower(title), id").fetchall()
  return [_describe(row, with_file_check=not published_only) for row in rows]


def get_song(song_id: str, published_only: bool = True) -> dict | None:
  condition = "AND is_published" if published_only else ""
  with connect() as connection:
    row = connection.execute(f"SELECT {COLUMNS} FROM music_tracks WHERE id = %s {condition}", (song_id,)).fetchone()
  return _describe(row, with_file_check=not published_only) if row else None


def song_file(song_id: str) -> tuple[Path, str] | None:
  """The file of a published song and its media type, or None (not published, or the file is missing)."""
  with connect() as connection:
    row = connection.execute(
      "SELECT file_name, media_type FROM music_tracks WHERE id = %s AND is_published AND media_type <> %s", (song_id, SPOTIFY)
    ).fetchone()
  if row is None:
    return None
  path = file_path(row[0])
  return (path, row[1]) if path.is_file() else None


def song_words_file(song_id: str) -> tuple[Path, str] | None:
  """The words file (PDF or picture) of a published song and its media type, or None."""
  with connect() as connection:
    row = connection.execute(
      "SELECT words_file_name, words_media_type FROM music_tracks WHERE id = %s AND is_published AND words_file_name IS NOT NULL",
      (song_id,),
    ).fetchone()
  if row is None:
    return None
  path = file_path(row[0])
  return (path, row[1]) if path.is_file() else None


def _change_words(song_id: str, words: tuple[Path, str] | None, remove_words: bool) -> None:
  """Puts a new words file in place of the old one, or removes it. Does nothing when neither is asked."""
  if words is None and not remove_words:
    return
  new_name, new_type = None, None
  if words is not None:
    new_type, extension = check_words_file(*words)
    new_name = f"{song_id}-words{extension}"
    _store(words[0], new_name)
  with connect() as connection:
    old = connection.execute("SELECT words_file_name FROM music_tracks WHERE id = %s", (song_id,)).fetchone()
    connection.execute(
      "UPDATE music_tracks SET words_file_name = %s, words_media_type = %s, updated_at = now() WHERE id = %s",
      (new_name, new_type, song_id),
    )
  if old and old[0] and old[0] != new_name:
    file_path(old[0]).unlink(missing_ok=True)


def remove_words_file(song_id: str) -> dict:
  """Takes away a song's PDF or picture of the words (its file is deleted), keeping everything else."""
  song = get_song(song_id, published_only=False)
  if song is None:
    raise MusicProblem("That song does not exist (it may have been deleted).")
  if not song.get("words_kind"):
    raise MusicProblem("This song has no PDF or picture of its words.")
  _change_words(song_id, None, True)
  return get_song(song_id, published_only=False)


def upload(path: Path, original_name: str, song_id: str, details: dict, words: tuple[Path, str] | None = None) -> dict:
  """Saves a song: its file into the music folder and its details into the table.

  A new song is hidden until published; one already there keeps its state and gets the new file and details.
  words, when given, is (path, original name) of a PDF or picture of the words (see _change_words); a words
  file already there is kept otherwise.
  """
  song_id = check_id(song_id)
  media_type = check_file(path, original_name)
  checked = check_details(details)
  if words is not None:
    check_words_file(*words)
  file_name = song_id + Path(original_name).suffix.lower()
  _store(path, file_name)
  size = file_path(file_name).stat().st_size
  with connect() as connection:
    old = connection.execute("SELECT file_name FROM music_tracks WHERE id = %s", (song_id,)).fetchone()
    row = connection.execute(
      f"""
      INSERT INTO music_tracks (id, title, author, lyrics, file_name, media_type, file_size, keywords, lyrics_html)
      VALUES (%s, %s, %s, %s, %s, %s, %s, COALESCE(%s, ''), %s)
      ON CONFLICT (id) DO UPDATE SET title = EXCLUDED.title, author = EXCLUDED.author, lyrics = EXCLUDED.lyrics,
        file_name = EXCLUDED.file_name, media_type = EXCLUDED.media_type, file_size = EXCLUDED.file_size,
        keywords = COALESCE(%s, music_tracks.keywords), updated_at = now(),
        lyrics_html = CASE WHEN %s THEN EXCLUDED.lyrics_html
                           WHEN music_tracks.lyrics = EXCLUDED.lyrics THEN music_tracks.lyrics_html END
      RETURNING {COLUMNS}
      """,
      (song_id, checked["title"], checked["author"], checked["lyrics"], file_name, media_type, size,
       checked["keywords"], checked["lyrics_html"], checked["keywords"], checked["has_lyrics_html"]),
    ).fetchone()
  # A file replaced by one of another kind (an MP3 by a WAV or MP4, say) leaves the old file behind; remove it.
  if old and old[0] != file_name:
    file_path(old[0]).unlink(missing_ok=True)
  if words is not None:
    _change_words(song_id, words, False)
    return get_song(song_id, published_only=False)
  return _describe(row, with_file_check=True)


def add_spotify(song_id: str, link: str, details: dict) -> dict:
  """Saves a Spotify item (a link in place of a file) with its details. A new one is hidden until published; one
  already there keeps its state and gets the new link and details. A song with a file cannot be turned into one (or
  the other way round): use another id."""
  song_id = check_id(song_id)
  spotify_link = check_spotify_link(link)
  checked = check_details(details)
  with connect() as connection:
    old = connection.execute("SELECT media_type FROM music_tracks WHERE id = %s", (song_id,)).fetchone()
    if old and old[0] != SPOTIFY:
      raise MusicProblem("That id is a song with a file. Choose another id for the Spotify item.")
    row = connection.execute(
      f"""
      INSERT INTO music_tracks (id, title, author, lyrics, file_name, media_type, file_size, keywords, spotify_link,
                                lyrics_html)
      VALUES (%s, %s, %s, %s, '', %s, 0, COALESCE(%s, ''), %s, %s)
      ON CONFLICT (id) DO UPDATE SET title = EXCLUDED.title, author = EXCLUDED.author, lyrics = EXCLUDED.lyrics,
        spotify_link = EXCLUDED.spotify_link, keywords = COALESCE(%s, music_tracks.keywords), updated_at = now(),
        lyrics_html = CASE WHEN %s THEN EXCLUDED.lyrics_html
                           WHEN music_tracks.lyrics = EXCLUDED.lyrics THEN music_tracks.lyrics_html END
      RETURNING {COLUMNS}
      """,
      (song_id, checked["title"], checked["author"], checked["lyrics"], SPOTIFY, checked["keywords"], spotify_link,
       checked["lyrics_html"], checked["keywords"], checked["has_lyrics_html"]),
    ).fetchone()
  return _describe(row, with_file_check=True)


def update_details(song_id: str, details: dict, words: tuple[Path, str] | None = None, remove_words: bool = False) -> dict:
  """Changes a song's title, author and words, and its words file when one is given or removed; the song's
  own file stays. For a Spotify item, details["spotify_link"] (when given) changes its link."""
  checked = check_details(details)
  if words is not None:
    check_words_file(*words)
  if details.get("spotify_link"):
    with connect() as connection:
      kind = connection.execute("SELECT media_type FROM music_tracks WHERE id = %s", (song_id,)).fetchone()
      if kind and kind[0] == SPOTIFY:
        connection.execute("UPDATE music_tracks SET spotify_link = %s WHERE id = %s", (check_spotify_link(details["spotify_link"]), song_id))
  with connect() as connection:
    row = connection.execute(
      f"""
      UPDATE music_tracks SET title = %s, author = %s, lyrics = %s, updated_at = now(),
        lyrics_html = CASE WHEN %s THEN %s WHEN lyrics = %s THEN lyrics_html END, keywords = COALESCE(%s, keywords)
      WHERE id = %s RETURNING {COLUMNS}
      """,
      (checked["title"], checked["author"], checked["lyrics"], checked["has_lyrics_html"], checked["lyrics_html"],
       checked["lyrics"], checked["keywords"], song_id),
    ).fetchone()
  if row is None:
    raise MusicProblem("That song does not exist (it may have been deleted).")
  if words is not None or remove_words:
    _change_words(song_id, words, remove_words)
    return get_song(song_id, published_only=False)
  return _describe(row, with_file_check=True)


def set_words_from_document(song_id: str, path: Path, original_name: str) -> dict:
  """Sets a song's words from a PDF or Word document, keeping their formatting (document_import.py); the plain
  text replaces the typed words, so the music search finds them."""
  from document_import import DocumentProblem, convert, save_images
  from document_split import whole_document

  try:
    document = convert(path, original_name)
  except DocumentProblem as problem:
    raise MusicProblem(str(problem)) from problem
  piece = whole_document(document)
  if piece is None:
    raise MusicProblem("No words were found in the document.")
  if len(piece.text) > LYRICS_LIMIT:
    raise MusicProblem(f"The words can be at most {LYRICS_LIMIT:,} characters.")
  save_images(document.images)
  with connect() as connection:
    row = connection.execute(
      f"UPDATE music_tracks SET lyrics = %s, lyrics_html = %s, updated_at = now() WHERE id = %s RETURNING {COLUMNS}",
      (piece.text, piece.html, song_id),
    ).fetchone()
  if row is None:
    raise MusicProblem("That song does not exist (it may have been deleted).")
  return _describe(row, with_file_check=True)


def set_published(song_id: str, published: bool) -> dict:
  with connect() as connection:
    row = connection.execute(
      f"UPDATE music_tracks SET is_published = %s WHERE id = %s RETURNING {COLUMNS}", (published, song_id)
    ).fetchone()
  if row is None:
    raise MusicProblem("That song does not exist (it may have been deleted).")
  return _describe(row, with_file_check=True)


def delete(song_id: str) -> dict:
  """Deletes a song, its file and its words file."""
  with connect() as connection:
    row = connection.execute(f"DELETE FROM music_tracks WHERE id = %s RETURNING {COLUMNS}", (song_id,)).fetchone()
  if row is None:
    raise MusicProblem("That song does not exist (it may have been deleted).")
  song = _describe(row, with_file_check=True)
  if song["file_name"]:
    file_path(song["file_name"]).unlink(missing_ok=True)
  if song["words_file_name"]:
    file_path(song["words_file_name"]).unlink(missing_ok=True)
  return song


def search_music(query: str, match_mode: str, page: int, per_page: int) -> dict:
  """Search the published songs' titles, authors, words and keywords, best match first (a song whose keywords
  match comes before one found only in its words).

  The same matching as the Other books (words in any form, all words, any word or an exact phrase). Each
  result has an excerpt of the words (or the title, for a song without words), with the words found
  wrapped in \\u0001 and \\u0002.
  """
  terms = parse_terms(query, match_mode)
  if not terms:
    raise ValueError("Enter at least one word or phrase to search for.")
  joiner = " || " if match_mode == "any" else " && "
  tsquery = joiner.join(["phraseto_tsquery('commentary_english', %s)"] * len(terms))
  with connect() as connection:
    if connection.execute(f"SELECT numnode({tsquery})", terms).fetchone()[0] == 0:
      raise ValueError("Enter at least one word or phrase to search for.")
    # The keywords are matched on their own (a small table, so no index is needed for them).
    keyword_match = f"(keywords <> '' AND to_tsvector('commentary_english', keywords) @@ ({tsquery}))"
    condition = f"is_published AND (search_vector @@ ({tsquery}) OR {keyword_match})"
    total = connection.execute(f"SELECT count(*) FROM music_tracks WHERE {condition}", [*terms, *terms]).fetchone()[0]
    rows = connection.execute(
      f"""
      SELECT id, title, author, media_type,
        ts_headline('commentary_english', CASE WHEN lyrics = '' THEN title ELSE lyrics END, ({tsquery}), %s)
      FROM music_tracks
      WHERE {condition}
      ORDER BY {keyword_match} DESC, ts_rank_cd(search_vector, ({tsquery}), 1) DESC, lower(title)
      LIMIT %s OFFSET %s
      """,
      [*terms, HEADLINE_OPTIONS, *terms, *terms, *terms, *terms, per_page, (page - 1) * per_page],
    ).fetchall()
  return {
    "query": query,
    "terms": terms,
    "total": total,
    "page": page,
    "per_page": per_page,
    "results": [
      {"id": song_id, "title": title, "author": author, "kind": _kind(media_type), "text": excerpt}
      for song_id, title, author, media_type, excerpt in rows
    ],
  }
