"""Pictures put in the admin editors with their Image button (added 2026-12-22 at the owner's request: "an image
button to the editor that uploads the picture to your site and shows it in notices and emails").

Drupal's image button sends the picture to the admin site, which runs scripts/manage_editor_images.py. The picture is
checked by its first bytes (PNG, JPEG, GIF or WebP; never SVG, which can carry scripts), turned the way the camera
held it, made at most MAX_WIDTH wide, and saved again as a JPEG, PNG or GIF (mail programs show those everywhere, WebP
not), so nothing the camera wrote (its place, its owner) is kept. It is named by its contents and served to anyone at
/editor-image/<name> on the public site (/api/editor-image/<name> on the live one), since the people reading an email
are not logged in. The admin site's address is never used.

contact.FormattedCleaner keeps an <img> only when image_tag() finds the picture here; every other picture is dropped.
A picture is never deleted by itself: the emails and notices already sent point to it.

The files are in data/editor-images/ (EDITOR_IMAGES_FOLDER overrides it; git- and docker-ignored, in the backup's
Files part).
"""

import hashlib
import io
import os
import re
from html import escape
from pathlib import Path
from urllib.parse import urlsplit

from site_icons import kind_of_picture

MAX_BYTES = 25 * 1024 * 1024
MAX_PIXELS = 100_000_000
# Twice the width an email shows a picture at, so it is sharp on a phone or a good screen.
MAX_WIDTH = 1200
MAX_HEIGHT = 2400
# The widest a picture is shown until someone drags it to another size: the usual width of an email.
SHOWN_WIDTH = 600
# An animated GIF is kept as it is (only its first picture would be left otherwise), so it must be small.
MAX_ANIMATION_BYTES = 5 * 1024 * 1024
# A picture with nothing see-through is saved as a JPEG when its PNG would be larger than this.
LARGE_PNG_BYTES = 300 * 1024
IMAGE_TYPES = {".jpg": "image/jpeg", ".png": "image/png", ".gif": "image/gif"}
IMAGE_NAME = re.compile(r"^[0-9a-f]{32}\.(jpg|png|gif)$")
IMAGE_PATH = re.compile(r"^(?:/api)?/editor-image/([0-9a-f]{32}\.(?:jpg|png|gif))$")
WIDTH = re.compile(r"^\s*(\d{1,5})(?:px)?\s*$")
ALTERNATIVE_TEXT_LIMIT = 500


class ImageProblem(Exception):
  """A picture that cannot be used, with words for the administrator."""


def folder() -> Path:
  return Path(os.environ.get("EDITOR_IMAGES_FOLDER") or Path(__file__).resolve().parent / "data" / "editor-images")


def address(name: str) -> str:
  """The picture's full public address. PUBLIC_API_URL when set (local development, where the API has its own port),
  else the site's address with /api."""
  site = os.environ.get("SITE_URL", "https://freestudy.bible").rstrip("/")
  base = os.environ.get("PUBLIC_API_URL") or f"{site}/api"
  return f"{base.rstrip('/')}/editor-image/{name}"


def image_file(name: str) -> tuple[Path, str] | None:
  """The saved picture and its type, or None."""
  if not IMAGE_NAME.match(name):
    return None
  path = folder() / name
  return (path, IMAGE_TYPES[path.suffix]) if path.is_file() else None


def upload(path: Path) -> dict:
  """Checks and saves a picture; returns {"name", "url", "width", "height"}."""
  if path.stat().st_size > MAX_BYTES:
    raise ImageProblem(f"The picture is too large: at most {MAX_BYTES // (1024 * 1024)} MB.")
  contents = path.read_bytes()
  if kind_of_picture(contents[:1024]) not in (".png", ".jpg", ".gif", ".webp"):
    raise ImageProblem("That file is not a picture the editor can use. Use a JPEG, PNG, GIF or WebP picture.")
  contents, extension, width, height = _prepared(contents)
  name = hashlib.sha256(contents).hexdigest()[:32] + extension
  target = folder() / name
  if not target.is_file():
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(f".{os.getpid()}.part")
    temporary.write_bytes(contents)
    temporary.replace(target)
  return {"name": name, "url": address(name), "width": width, "height": height}


def _prepared(contents: bytes) -> tuple[bytes, str, int, int]:
  from PIL import Image, ImageOps

  try:
    with Image.open(io.BytesIO(contents)) as image:
      if image.width * image.height > MAX_PIXELS:
        raise ImageProblem("The picture has too many pixels. Make it smaller first.")
      if image.format == "GIF" and getattr(image, "is_animated", False):
        if len(contents) > MAX_ANIMATION_BYTES:
          raise ImageProblem(f"A moving GIF can be at most {MAX_ANIMATION_BYTES // (1024 * 1024)} MB.")
        return contents, ".gif", image.width, image.height
      image = ImageOps.exif_transpose(image)
      is_photograph = image.format == "JPEG" or contents[:3] == b"\xff\xd8\xff"
      has_transparency = image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info
      picture = image.convert("RGBA" if has_transparency else "RGB")
  except ImageProblem:
    raise
  except Exception as error:
    raise ImageProblem("The picture could not be read. It may be damaged.") from error
  if has_transparency and picture.getchannel("A").getextrema()[0] == 255:
    picture, has_transparency = picture.convert("RGB"), False
  picture.thumbnail((MAX_WIDTH, MAX_HEIGHT), Image.Resampling.LANCZOS)
  if not is_photograph:
    output = io.BytesIO()
    picture.save(output, "PNG", optimize=True)
    if has_transparency or output.tell() <= LARGE_PNG_BYTES:
      return output.getvalue(), ".png", picture.width, picture.height
  output = io.BytesIO()
  picture.save(output, "JPEG", quality=85, optimize=True, progressive=True)
  return output.getvalue(), ".jpg", picture.width, picture.height


def _our_hosts() -> set[str]:
  hosts = {"freestudy.bible", "www.freestudy.bible", "bible-and-beyond.com", "www.bible-and-beyond.com"}
  return hosts | {(urlsplit(address("")).netloc or "").lower()}


def name_in(source: str) -> str | None:
  """The name of the uploaded picture an address points at, or None when it is any other address."""
  try:
    parts = urlsplit((source or "").strip())
  except ValueError:
    return None
  if parts.netloc:
    if parts.scheme not in ("http", "https") or parts.netloc.lower() not in _our_hosts():
      return None
  elif parts.scheme:
    return None
  found = IMAGE_PATH.match(parts.path)
  return found[1] if found else None


def image_tag(attributes: dict) -> str | None:
  """The <img> to keep for one from the editor, or None for a picture that was not uploaded here. Its address is
  written in full, so it shows in emails too. It keeps the width it was dragged to, else its own up to SHOWN_WIDTH
  (the editor writes a picture's own width when it was not dragged to another): Outlook goes by the width attribute, other programs also shrink it to a phone's screen by the style."""
  name = name_in(attributes.get("src") or "")
  found = image_file(name) if name else None
  if found is None:
    return None
  from PIL import Image

  try:
    with Image.open(found[0]) as image:
      own_width = image.width
  except Exception:
    return None
  asked = WIDTH.match(attributes.get("width") or "")
  was_resized = asked and 0 < int(asked[1]) < own_width
  width = int(asked[1]) if was_resized else min(own_width, SHOWN_WIDTH)
  alternative_text = " ".join((attributes.get("alt") or "").split())[:ALTERNATIVE_TEXT_LIMIT]
  return (
    f'<img src="{escape(address(name), quote=True)}" alt="{escape(alternative_text, quote=True)}"'
    f' width="{width}" style="max-width:100%;height:auto">'
  )
