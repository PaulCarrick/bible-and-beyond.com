"""Members' own pictures as backgrounds for the verse cards they make (added 2026-12-22 at the owner's request):
"Use your own picture" in Make your own card (custom_cards.py).

- Only a logged-in member can upload one, and only that member ever sees or uses it: a picture is looked for in the
  member's own folder and nowhere else, so another member's id finds nothing.
- The picture is read with Pillow, turned the way the camera meant (EXIF), made at most LONGEST_SIDE pixels on its
  longer side and saved again as a JPEG, so nothing of the uploaded file is kept: no EXIF data (a phone's photo can
  carry where it was taken), no other format. The page shrinks a large photo before sending it, so the upload fits
  nginx's 1 MB limit on the API. The whole picture is kept, and shown when it is of the card's shape
  (message_cards.card_size); otherwise the card shows its middle.
- The files are data/card-pictures/<user id>/<random key>.jpg with a <random key>-thumbnail.webp
  (CARD_PICTURES_FOLDER overrides the folder), never in a database. As a card's background its id is "own-<key>".
- A card kept on My cards is a finished picture of its own (saved_cards.py), so removing a picture here changes no
  card already made, and the groups' messages that use a saved card need nothing from here.
"""

import io
import os
import re
import secrets
import shutil
from pathlib import Path

LONGEST_SIDE = 2000
THUMBNAIL_WIDTH = 240
JPEG_QUALITY = 88
MAX_UPLOAD_BYTES = 1_000_000
MAX_PIXELS = 40_000_000
MAX_PICTURES = 20
PREFIX = "own-"
_ID_PATTERN = re.compile(r"own-[0-9a-f]{32}")


class CardPictureProblem(Exception):
  """The picture cannot be used; the text says why and is fit to show the member."""


def folder() -> Path:
  return Path(os.environ.get("CARD_PICTURES_FOLDER", Path(__file__).resolve().parent / "data" / "card-pictures"))


def _member_folder(user_id: int) -> Path:
  return folder() / str(int(user_id))


def is_own(background_id: str) -> bool:
  """Whether a card's background is a member's own picture (rather than one of the site's)."""
  return background_id.startswith(PREFIX)


def picture_file(user_id: int, picture_id: str, thumbnail: bool = False) -> Path | None:
  """The file of one of this member's own pictures, or None (another member's is never found)."""
  if not _ID_PATTERN.fullmatch(picture_id):
    return None
  key = picture_id.removeprefix(PREFIX)
  path = _member_folder(user_id) / (f"{key}-thumbnail.webp" if thumbnail else f"{key}.jpg")
  return path if path.is_file() else None


def list_pictures(user_id: int) -> list[dict]:
  """The member's own pictures, newest first, as backgrounds ({id, title, thumbnail}, like
  custom_cards.backgrounds)."""
  files = sorted(_member_folder(user_id).glob("*.jpg"), key=lambda path: path.stat().st_mtime_ns, reverse=True)
  return [_describe(PREFIX + path.stem) for path in files]


def _describe(picture_id: str) -> dict:
  return {"id": picture_id, "title": "Your picture", "thumbnail": f"/card-pictures/{picture_id}/thumbnail"}


def _read(data: bytes):
  """The uploaded picture, upright, on white where it was see-through, and no larger than is useful."""
  from PIL import Image, ImageOps

  Image.MAX_IMAGE_PIXELS = MAX_PIXELS
  try:
    picture = Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP", "GIF"))
    if picture.width * picture.height > MAX_PIXELS:
      raise CardPictureProblem("That picture is too large.")
    picture.load()
  except CardPictureProblem:
    raise
  except Image.DecompressionBombError as error:
    raise CardPictureProblem("That picture is too large.") from error
  except Exception as error:
    raise CardPictureProblem(
      "That file is not a picture this site can read. Please choose a JPEG, PNG or WebP picture."
    ) from error
  picture = ImageOps.exif_transpose(picture)
  if picture.has_transparency_data:
    picture = picture.convert("RGBA")
    background = Image.new("RGB", picture.size, "white")
    background.paste(picture, mask=picture.getchannel("A"))
    picture = background
  else:
    picture = picture.convert("RGB")
  picture.thumbnail((LONGEST_SIDE, LONGEST_SIDE), Image.Resampling.LANCZOS)
  # A picture made afresh carries none of the file's own information (EXIF, comments, colour profile).
  clean = Image.new("RGB", picture.size)
  clean.paste(picture)
  return clean


def save(user_id: int, data: bytes) -> dict:
  """Keeps a picture the member uploaded; returns it as a background."""
  if not data:
    raise CardPictureProblem("Please choose a picture.")
  if len(data) > MAX_UPLOAD_BYTES:
    raise CardPictureProblem("That picture is too large (at most 1 MB).")
  if len(list_pictures(user_id)) >= MAX_PICTURES:
    raise CardPictureProblem(f"You have {MAX_PICTURES} pictures, the most you can keep. Remove one first.")
  picture = _read(data)
  key = secrets.token_hex(16)
  target = _member_folder(user_id)
  small = picture.copy()
  small.thumbnail((THUMBNAIL_WIDTH, 2 * THUMBNAIL_WIDTH))
  try:
    target.mkdir(parents=True, exist_ok=True)
    small.save(target / f"{key}-thumbnail.webp", "WEBP", quality=80)
    # Under another name until it is whole, as the .jpg is what lists it.
    temporary = target / f"{key}.tmp"
    picture.save(temporary, "JPEG", quality=JPEG_QUALITY, optimize=True)
    temporary.replace(target / f"{key}.jpg")
  except OSError as error:
    raise CardPictureProblem("The picture could not be saved. Please try again later.") from error
  return _describe(PREFIX + key)


def remove(user_id: int, picture_id: str) -> bool:
  """Deletes one of the member's own pictures; False when there is no such picture. Cards already made keep
  theirs."""
  path = picture_file(user_id, picture_id)
  if path is None:
    return False
  path.unlink(missing_ok=True)
  path.with_name(f"{path.stem}-thumbnail.webp").unlink(missing_ok=True)
  return True


def remove_all(user_id: int) -> None:
  """Deletes every picture of a member whose account is being deleted."""
  shutil.rmtree(_member_folder(user_id), ignore_errors=True)
