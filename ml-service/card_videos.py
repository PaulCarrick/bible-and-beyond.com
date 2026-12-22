"""A verse card with a song, as an MP4 (added 2026-12-22 at the owner's request).

- The picture is one of the member's saved cards (saved_cards.py: the maker saves the card before it asks for the
  video), the music one of the songs the member may use (card_songs.py). A song from Christian media is named in small
  letters at the top of the picture, with its author line, since its recording may ask for credit.
- Making one takes the server from a few seconds to a minute or two, longer than a page may wait, so start() puts it
  in line and the page asks status() until it is ready. **One video is made at a time**, on one processor at the
  lowest priority, so the site stays quick; at most MAX_WAITING wait, one for each member, VIDEOS_PER_DAY a day.
- H.264 with yuv420p and AAC, even sides and its index at the front: what phones and message programs play.
- **Kept for a month** (the owner's rule, the same day: "more like the video is deleted after a month") and listed on
  My cards: a row in card_videos (migration 156) and data/card-videos/<user id>/<key>.mp4 with its picture, <key>.jpg
  (CARD_VIDEOS_FOLDER overrides the folder). keep_until moves to a month after each time the video goes out in a
  message or a notice takes effect, and a video waiting in a scheduled email stays until that has gone (remove_old,
  run by the five-minute job). MAX_VIDEOS a member. A file without a row (made before migration 156) gets one (_adopt).
- **One video a card** (the owner's request, the same day): a new video of a card takes the place of its old one, with
  the same row and key, so the scheduled emails and notices that have it, and links already sent, play the new one. The
  old one stays until the new one is ready, and when that fails. Videos from before migration 157 name no card and stay.
- **Used in messages**: an administrator chooses one of their own (admin_videos, chosen) for a group's message, a
  scheduled email or Email a member, which shows its picture with a play mark, linked to its page (message_card), and
  for a notice, which plays it in place. The page (/card-video/<key>) is open to anyone who has the link, with no
  login: group contacts have no account. The key is random, and only the member sees it until they send it.
- The line itself is only in memory, so a restart forgets a video not yet made and the page says to make it again.
"""

import base64
import io
import logging
import os
import re
import secrets
import shutil
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from html import escape
from pathlib import Path

import card_songs
import message_cards
import saved_cards
from card_songs import CardSongProblem
from message_cards import NOTICE_FONT_PATH
from search import connect
from site_settings import get_public_settings

LENGTHS = (30, 60, card_songs.MAX_SECONDS)  # seconds; the last is the whole song, up to ten minutes
FADE_SECONDS = 2
FRAMES_PER_SECOND = 5
VIDEOS_PER_DAY = 20
MAX_WAITING = 10
MAX_VIDEOS = 30
POSTER_QUALITY = 88
MAKE_TIMEOUT_SECONDS = 600
CREDIT_SIZE = 20
TITLE_LENGTH = 60
_KEY_PATTERN = re.compile(r"[0-9a-f]{32}")

logger = logging.getLogger(__name__)
_line = ThreadPoolExecutor(max_workers=1, thread_name_prefix="card-video")
_lock = threading.Lock()
# Each video asked for since the service started and not yet ready: {key: {"user_id", "state", "problem"}}.
_videos: dict[str, dict] = {}
_made_today: dict[int, tuple[date, int]] = {}


class CardVideoProblem(Exception):
  """The video cannot be made; the text says why and is fit to show the member."""

  def __init__(self, message: str, status_code: int = 422):
    super().__init__(message)
    self.status_code = status_code


def folder() -> Path:
  return Path(os.environ.get("CARD_VIDEOS_FOLDER", Path(__file__).resolve().parent / "data" / "card-videos"))


def _path(user_id: int, key: str) -> Path:
  return folder() / str(int(user_id)) / f"{key}.mp4"


def start(user_id: int, card_id: int, song_id: str, seconds: int) -> dict:
  """Puts a video in line. Answers {"id", "state"}, as status() does."""
  if seconds not in LENGTHS:
    raise CardVideoProblem("Choose how much of the song to use.")
  try:
    card = saved_cards.get_card(user_id, card_id)
    picture = saved_cards.card_file(user_id, card_id)
  except saved_cards.SavedCardProblem as problem:
    raise CardVideoProblem(str(problem), 404)
  try:
    song = card_songs.find(user_id, song_id)
    card_songs.check_space(folder())
  except CardSongProblem as problem:
    raise CardVideoProblem(str(problem), problem.status_code)
  with connect() as connection:
    old_video = connection.execute("SELECT key FROM card_videos WHERE user_id = %s AND card_id = %s", (user_id, card_id)).fetchone()
  if old_video is None and len(list_videos(user_id)) >= MAX_VIDEOS:
    raise CardVideoProblem(f"You can keep {MAX_VIDEOS} videos. Delete one on My cards first.", 409)
  key = old_video[0] if old_video else secrets.token_hex(16)
  with _lock:
    waiting = [video for video in _videos.values() if video["state"] == "making"]
    if any(video["user_id"] == user_id for video in waiting):
      raise CardVideoProblem("Your last video is still being made. Please wait until it is ready.", 409)
    if len(waiting) >= MAX_WAITING:
      raise CardVideoProblem("Many videos are being made right now. Please try again in a few minutes.", 503)
    day, count = _made_today.get(user_id, (date.today(), 0))
    count = count if day == date.today() else 0
    if count >= VIDEOS_PER_DAY:
      raise CardVideoProblem(f"You can make {VIDEOS_PER_DAY} videos a day. Please make more tomorrow.", 429)
    _made_today[user_id] = (date.today(), count + 1)
    # A member's earlier failures are of no use once they start another.
    for old in [old for old, video in _videos.items() if video["user_id"] == user_id]:
      del _videos[old]
    _videos[key] = {"user_id": user_id, "state": "making", "problem": ""}
  # Read now, so a card changed or deleted while the video waits does not change it.
  _line.submit(_make, user_id, key, _picture(picture, song), song, seconds, card)
  return {"id": key, "state": "making"}


def status(user_id: int, key: str) -> dict:
  """{"id", "state": "making" | "ready" | "failed", "problem"} of one of this member's videos."""
  if _KEY_PATTERN.fullmatch(key):
    # The one being made first: while it is, the card's old video is still there under the same key.
    with _lock:
      video = _videos.get(key)
      if video and video["user_id"] == user_id:
        return {"id": key, "state": video["state"], "problem": video["problem"]}
    if _path(user_id, key).is_file():
      return {"id": key, "state": "ready", "problem": ""}
  raise CardVideoProblem("That video is no longer here. Please make it again.", 404)


def video_file(user_id: int, key: str) -> Path | None:
  """The finished video, or None (another member's is never found)."""
  path = _path(user_id, key)
  return path if _KEY_PATTERN.fullmatch(key) and path.is_file() else None


def _title(card: dict) -> str:
  words = " ".join((card["caption"] or card["words"]).split())
  return words if len(words) <= TITLE_LENGTH else words[:TITLE_LENGTH - 1].rstrip() + "…"


def _picture(path: Path, song: dict):
  """The card for the video: sides made even, as H.264 needs, and a song of the site named at the top."""
  from PIL import Image, ImageDraw, ImageFont

  with Image.open(path) as opened:
    card = opened.convert("RGB")
  card = card.crop((0, 0, card.width - card.width % 2, card.height - card.height % 2))
  if not song["is_own"]:
    font = ImageFont.truetype(str(NOTICE_FONT_PATH), CREDIT_SIZE)
    credit = "Music: " + song["title"] + (f" – {song['author']}" if song["author"] else "")
    while font.getlength(credit) > card.width - 40:
      credit = credit[:-2].rstrip() + "…"
    ImageDraw.Draw(card).text(
      (card.width / 2, 12), credit, font=font, anchor="ma", fill="white", stroke_width=2, stroke_fill="black"
    )
  return card


def _make(user_id: int, key: str, picture_of_card, song: dict, seconds: int, card: dict) -> None:
  """Makes one video (in the line's own thread), then puts it in the place of the card's old one, if any."""
  target = _path(user_id, key)
  picture, unfinished = target.with_suffix(".png"), target.with_suffix(".tmp")
  poster = target.with_suffix(".poster")
  problem = ""
  try:
    target.parent.mkdir(parents=True, exist_ok=True)
    picture_of_card.save(picture, compress_level=1)
    fade = [] if seconds == card_songs.MAX_SECONDS else ["-af", f"afade=t=out:st={seconds - FADE_SECONDS}:d={FADE_SECONDS}"]
    card_songs.run_ffmpeg(
      ["-framerate", str(FRAMES_PER_SECOND), "-i", str(picture),
       *card_songs.song_input(song["path"], song["reader"]),
       "-map", "0:v:0", "-map", "1:a:0", "-map_metadata", "-1", "-t", str(seconds), "-shortest",
       # The picture is read and its colors changed once, then that frame is repeated until the song ends.
       "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,loop=loop=-1:size=1:start=0",
       "-c:v", "libx264", "-preset", "veryfast", "-tune", "stillimage", "-crf", "20", "-threads", "1",
       "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
       *fade, "-c:a", "aac", "-b:a", "160k", "-ac", "2", "-ar", "44100", "-movflags", "+faststart", "-f", "mp4", str(unfinished)],
      MAKE_TIMEOUT_SECONDS,
    )
    picture_of_card.save(poster, "JPEG", quality=POSTER_QUALITY)
    with connect() as connection:
      connection.execute(
        """
        INSERT INTO card_videos (user_id, key, title, song_title, card_id)
        VALUES (%s, %s, %s, %s, (SELECT id FROM saved_cards WHERE id = %s))
        ON CONFLICT (key) DO UPDATE SET title = EXCLUDED.title, song_title = EXCLUDED.song_title, created_at = now(),
          keep_until = GREATEST(card_videos.keep_until, EXCLUDED.keep_until)
        """,
        (user_id, key, _title(card), song["title"], card["id"]),
      )
      poster.replace(target.with_suffix(".jpg"))
      unfinished.replace(target)
  except subprocess.TimeoutExpired:
    problem = "The video took too long to make. Please choose less of the song."
    logger.warning("A card video took more than %s seconds", MAKE_TIMEOUT_SECONDS)
  except Exception as error:
    problem = "The video could not be made with that song. Please try another one."
    details = (getattr(error, "stderr", b"") or b"").decode(errors="replace")[-500:]
    logger.warning("A card video could not be made: %s %s", type(error).__name__, details)
  finally:
    picture.unlink(missing_ok=True)
    unfinished.unlink(missing_ok=True)
    poster.unlink(missing_ok=True)
  with _lock:
    if problem:
      _videos[key] = {"user_id": user_id, "state": "failed", "problem": problem}
    else:
      _videos.pop(key, None)


# --- the videos kept ---------------------------------------------------------------------------------------


def _adopt(user_id: int) -> None:
  """Keeps the member's videos that have no row yet: those made before videos were kept (migration 156)."""
  files = {path.stem: path for path in (folder() / str(int(user_id))).glob("*.mp4") if _KEY_PATTERN.fullmatch(path.stem)}
  if not files:
    return
  with connect() as connection:
    known = {row[0] for row in connection.execute("SELECT key FROM card_videos WHERE key = ANY (%s)", (list(files),)).fetchall()}
    for key in files.keys() - known:
      try:
        card_songs.run_ffmpeg(["-i", str(files[key]), "-frames:v", "1", "-f", "image2", str(files[key].with_suffix(".jpg"))], 60)
        connection.execute(
          """
          INSERT INTO card_videos (user_id, key, title, created_at, keep_until)
          VALUES (%s, %s, 'Verse card', to_timestamp(%s), to_timestamp(%s) + interval '1 month') ON CONFLICT DO NOTHING
          """,
          (user_id, key, files[key].stat().st_mtime, files[key].stat().st_mtime),
        )
      except (OSError, subprocess.SubprocessError) as problem:
        logger.warning("A card video could not be listed: %s", type(problem).__name__)


def list_videos(user_id: int) -> list[dict]:
  """The member's videos, newest first."""
  _adopt(user_id)
  with connect() as connection:
    rows = connection.execute(
      "SELECT id, key, title, song_title, created_at, keep_until, card_id FROM card_videos WHERE user_id = %s ORDER BY created_at DESC, id DESC",
      (user_id,),
    ).fetchall()
  return [
    {
      "id": key, "number": number, "title": title, "song": song, "created_at": created.isoformat(),
      "keep_until": keep_until.isoformat(), "card_id": card_id,
    }
    for number, key, title, song, created, keep_until, card_id in rows
    if _path(user_id, key).is_file()
  ]


def _remove_files(user_id: int, key: str) -> None:
  _path(user_id, key).unlink(missing_ok=True)
  _path(user_id, key).with_suffix(".jpg").unlink(missing_ok=True)


def delete(user_id: int, key: str) -> None:
  with connect() as connection:
    found = connection.execute("DELETE FROM card_videos WHERE user_id = %s AND key = %s RETURNING id", (user_id, key)).fetchone()
  if found is None:
    raise CardVideoProblem("That video is not one of yours.", 404)
  _remove_files(user_id, key)


def remove_old() -> int:
  """Deletes the videos past their month, except one a scheduled email or card has still to send. Returns how many."""
  with connect() as connection:
    rows = connection.execute(
      """
      DELETE FROM card_videos v WHERE keep_until < now()
        AND NOT EXISTS (SELECT 1 FROM group_schedules s WHERE s.saved_video_id = v.id AND s.next_run_at IS NOT NULL)
        AND NOT EXISTS (SELECT 1 FROM scheduled_cards c WHERE c.video_id = v.id AND c.finished_at IS NULL)
      RETURNING user_id, key
      """
    ).fetchall()
  for user_id, key in rows:
    _remove_files(user_id, key)
  return len(rows)


def keep_for_message(connection, video_id: int | None, goes_out_at=None) -> None:
  """A video going out in a message now, or at goes_out_at, is kept for a month from then."""
  if video_id is not None:
    connection.execute(
      "UPDATE card_videos SET keep_until = GREATEST(keep_until, coalesce(%s, now()) + interval '1 month') WHERE id = %s",
      (goes_out_at, video_id),
    )


# --- in messages -------------------------------------------------------------------------------------------


def public_address(key: str, file: str = "") -> str:
  """The video's page, open to anyone with the link. PUBLIC_API_URL when set (local development, where the API has its
  own port), else the site's address with /api."""
  site = os.environ.get("SITE_URL", "https://freestudy.bible").rstrip("/")
  base = os.environ.get("PUBLIC_API_URL") or f"{site}/api"
  return f"{base.rstrip('/')}/card-video/{key}{file}"


def public_file(key: str, suffix: str = ".mp4") -> Path | None:
  """A video by its key alone (or its picture, ".jpg"), or None when there is none (any more)."""
  if not _KEY_PATTERN.fullmatch(key):
    return None
  with connect() as connection:
    row = connection.execute("SELECT user_id FROM card_videos WHERE key = %s", (key,)).fetchone()
  path = _path(row[0], key).with_suffix(suffix) if row else None
  return path if path and path.is_file() else None


def page(key: str) -> str | None:
  """The small page that plays a video (HTML), or None when it is gone."""
  if public_file(key) is None:
    return None
  with connect() as connection:
    title, song = connection.execute("SELECT title, song_title FROM card_videos WHERE key = %s", (key,)).fetchone()
  site = escape(get_public_settings()["title"])
  picture, video = escape(public_address(key, "/picture")), escape(public_address(key, "/file"))
  music = f'<p class="music">Music: {escape(song)}</p>' if song else ""
  home = escape(os.environ.get("SITE_URL", "https://freestudy.bible"))
  return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex"><title>{escape(title)} – {site}</title>
<meta property="og:title" content="{escape(title)}"><meta property="og:site_name" content="{site}">
<meta property="og:image" content="{picture}">
<style>
body {{ font-family: Georgia, serif; margin: 0; padding: 1rem; background: #14202c; color: #eef3f8; text-align: center; }}
video {{ display: block; margin: 0 auto 1rem; max-width: 100%; max-height: 82vh; border-radius: 8px; }}
h1 {{ font-size: 1.2rem; margin: 0 0 0.25rem; }} p {{ margin: 0.25rem 0; }} a {{ color: #9cc8f5; }}
</style></head><body>
<video controls playsinline preload="metadata" controlslist="nodownload" poster="{picture}" src="{video}"></video>
<h1>{escape(title)}</h1>{music}<p><a href="{home}">{site}</a></p></body></html>"""


def _with_play_mark(picture):
  """The video's picture with a round play mark in the middle, so an email shows that it plays."""
  from PIL import Image, ImageDraw

  mark = Image.new("RGBA", picture.size)
  drawing = ImageDraw.Draw(mark)
  across, down = picture.width / 2, picture.height / 2
  radius = min(picture.size) * 0.09
  drawing.ellipse((across - radius, down - radius, across + radius, down + radius), fill=(0, 0, 0, 150), outline="white", width=max(2, int(radius / 14)))
  side = radius * 0.5
  drawing.polygon([(across - side * 0.75, down - side), (across - side * 0.75, down + side), (across + side * 1.1, down)], fill="white")
  return Image.alpha_composite(picture.convert("RGBA"), mark).convert("RGB")


def admin_videos(user_id: int) -> list[dict]:
  """For the Drupal admin: the account's videos, each with its picture as a small data: address."""
  from PIL import Image

  videos = []
  for video in list_videos(user_id):
    path = _path(user_id, video["id"]).with_suffix(".jpg")
    if not path.is_file():
      continue
    with Image.open(path) as opened:
      opened.thumbnail((saved_cards.THUMBNAIL, saved_cards.THUMBNAIL * 2))
      small = _with_play_mark(opened)
    data = io.BytesIO()
    small.save(data, "JPEG", quality=80)
    videos.append({
      "id": video["number"], "title": video["title"], "song": video["song"], "created_at": video["created_at"],
      "thumbnail": "data:image/jpeg;base64," + base64.b64encode(data.getvalue()).decode(),
    })
  return videos


def chosen(details: dict, user_id: int | None = None) -> tuple[int, int] | None:
  """The video chosen for a message (details["saved_video"]) as (user id, video id), None when none was. It must be one
  of the sender's own: user_id's, or those of the site account of details["admin"] (their Drupal uid and email)."""
  if not details.get("saved_video"):
    return None
  if user_id is None:
    admin = details.get("admin") or {}
    account = saved_cards.account_for_admin(int(admin.get("uid") or 0), str(admin.get("email") or ""))
    if account is None:
      raise CardVideoProblem("Your Drupal account is not linked to a site account, so it has no videos.")
    user_id = account["id"]
  try:
    video_id = int(details["saved_video"])
  except (TypeError, ValueError):
    raise CardVideoProblem("That video could not be found.", 404)
  with connect() as connection:
    row = connection.execute("SELECT key FROM card_videos WHERE id = %s AND user_id = %s", (video_id, user_id)).fetchone()
  if row is None or not _path(user_id, row[0]).is_file():
    raise CardVideoProblem("That video could not be found. It may have been deleted.", 404)
  return user_id, video_id


def of_card(user_id: int, card_id: int | None) -> int:
  """The number of the video made of one of the member's saved cards, to send in place of its picture."""
  with connect() as connection:
    row = connection.execute("SELECT id, key FROM card_videos WHERE user_id = %s AND card_id = %s", (user_id, card_id)).fetchone()
  if row is None or not _path(user_id, row[1]).with_suffix(".jpg").is_file():
    raise CardVideoProblem("That card has no video yet. Make one with Video with music on My cards first.")
  return row[0]


def message_card(user_id: int, video_id: int) -> message_cards.MessageCard:
  """The video for a message that is going out: its picture with a play mark, linked to its page. Keeps it a month."""
  from PIL import Image

  with connect() as connection:
    row = connection.execute("SELECT key FROM card_videos WHERE id = %s AND user_id = %s", (video_id, user_id)).fetchone()
    keep_for_message(connection, video_id)
  path = _path(user_id, row[0]).with_suffix(".jpg") if row else None
  if path is None or not path.is_file():
    raise CardVideoProblem("That video could not be found. It may have been deleted.", 404)
  with Image.open(path) as opened:
    card = message_cards.save_card(_with_play_mark(opened))
  card.link = public_address(row[0])
  return card


def remove_all(user_id: int) -> None:
  """Deletes the videos of an account that is being deleted."""
  shutil.rmtree(folder() / str(int(user_id)), ignore_errors=True)
