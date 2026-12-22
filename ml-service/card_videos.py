"""A verse card with a song, as an MP4 the member downloads (added 2026-12-22 at the owner's request).

- The picture is one of the member's saved cards (saved_cards.py: the maker saves the card before it asks for the
  video), the music one of the songs the member may use (card_songs.py). A song from Christian media is named in small
  letters at the top of the picture, with its author line, since its recording may ask for credit.
- Making one takes the server from a few seconds to a minute or two, longer than a page may wait, so start() puts it
  in line and the page asks status() until it is ready. **One video is made at a time**, on one processor at the
  lowest priority, so the site stays quick; at most MAX_WAITING wait, one for each member, VIDEOS_PER_DAY a day.
- H.264 with yuv420p and AAC, even sides and its index at the front: what phones and message programs play.
- The files are data/card-videos/<user id>/<random key>.mp4 (CARD_VIDEOS_FOLDER overrides the folder), served only to
  their member, deleted after a day and not in the backups: a video can be made again from the card and the song. The
  line itself is only in memory, so a restart forgets a video not yet made and the page says to make it again.
"""

import logging
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import card_songs
import saved_cards
from card_songs import CardSongProblem
from message_cards import NOTICE_FONT_PATH

LENGTHS = (30, 60, card_songs.MAX_SECONDS)  # seconds; the last is the whole song, up to ten minutes
FADE_SECONDS = 2
FRAMES_PER_SECOND = 5
VIDEOS_PER_DAY = 20
MAX_WAITING = 10
KEEP_SECONDS = 24 * 3600
MAKE_TIMEOUT_SECONDS = 600
CREDIT_SIZE = 20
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
    picture = saved_cards.card_file(user_id, card_id)
  except saved_cards.SavedCardProblem as problem:
    raise CardVideoProblem(str(problem), 404)
  try:
    song = card_songs.find(user_id, song_id)
    card_songs.check_space(folder())
  except CardSongProblem as problem:
    raise CardVideoProblem(str(problem), problem.status_code)
  remove_old()
  key = secrets.token_hex(16)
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
  _line.submit(_make, user_id, key, _picture(picture, song), song, seconds)
  return {"id": key, "state": "making"}


def status(user_id: int, key: str) -> dict:
  """{"id", "state": "making" | "ready" | "failed", "problem"} of one of this member's videos."""
  if _KEY_PATTERN.fullmatch(key):
    if _path(user_id, key).is_file():
      return {"id": key, "state": "ready", "problem": ""}
    with _lock:
      video = _videos.get(key)
      if video and video["user_id"] == user_id:
        return {"id": key, "state": video["state"], "problem": video["problem"]}
  raise CardVideoProblem("That video is no longer here. Please make it again.", 404)


def video_file(user_id: int, key: str) -> Path | None:
  """The finished video, or None (another member's is never found)."""
  path = _path(user_id, key)
  return path if _KEY_PATTERN.fullmatch(key) and path.is_file() else None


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


def _make(user_id: int, key: str, card, song: dict, seconds: int) -> None:
  """Makes one video (in the line's own thread)."""
  target = _path(user_id, key)
  picture, unfinished = target.with_suffix(".png"), target.with_suffix(".tmp")
  problem = ""
  try:
    target.parent.mkdir(parents=True, exist_ok=True)
    card.save(picture, compress_level=1)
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
    unfinished.rename(target)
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
  with _lock:
    if problem:
      _videos[key] = {"user_id": user_id, "state": "failed", "problem": problem}
    else:
      _videos.pop(key, None)


def remove_old() -> None:
  """Deletes the videos more than a day old."""
  for path in folder().glob("*/*"):
    if time.time() - path.stat().st_mtime > KEEP_SECONDS:
      path.unlink(missing_ok=True)


def remove_all(user_id: int) -> None:
  """Deletes the videos of an account that is being deleted."""
  shutil.rmtree(folder() / str(int(user_id)), ignore_errors=True)
