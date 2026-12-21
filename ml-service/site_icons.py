"""The site's two icons, which an administrator can replace on the Drupal Site settings screen.

  header  the emblem in the header, beside the site name (frontend/public/logo-icon.svg until replaced)
  tab     the icon on the browser tab (frontend/public/favicon.svg until replaced)

An uploaded icon is kept as a file in data/site-icons/ (header.png, tab.svg ...), never in a database, and
the Python service serves it at /site-icon/<kind>. GET /site-settings tells the page which are replaced
(public_paths), with the file's time as a version so a browser fetches a new icon at once. Drupal runs
scripts/manage_site_icons.py, which calls these functions.

A site address (site_brands.py: bible.orcas.church, community.orcas.church ...) may have icons of its own, kept the
same way in data/site-icons/brands/<marker>/ and served at /site-icon/<kind>?site=<marker>. Every function here takes
brand=None for the site's own icons, or a brand's marker.
"""

import base64
import os
import re
import shutil
from pathlib import Path

KINDS = {"header": "the header emblem", "tab": "the browser-tab icon"}
TYPES = {
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".webp": "image/webp",
  ".gif": "image/gif",
  ".ico": "image/x-icon",
  ".svg": "image/svg+xml",
}
MAX_BYTES = 1024 * 1024


class IconProblem(Exception):
  """The icon cannot be used; the text says why and is fit to show the administrator."""


def icons_folder() -> Path:
  return Path(os.environ.get("SITE_ICONS_FOLDER", Path(__file__).resolve().parent / "data" / "site-icons"))


BRAND_MARKER = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")


def folder_for(brand: str | None = None) -> Path:
  """The folder of the site's own icons, or of a brand's (data/site-icons/brands/<marker>)."""
  if brand is None:
    return icons_folder()
  if not isinstance(brand, str) or not BRAND_MARKER.match(brand):
    raise IconProblem("That site address marker is not valid.")
  return icons_folder() / "brands" / brand


def remove_brand(brand: str) -> None:
  """Deletes every icon of a brand (when the brand itself is deleted)."""
  shutil.rmtree(folder_for(brand), ignore_errors=True)


def _check_kind(kind: str) -> str:
  if kind not in KINDS:
    raise IconProblem("The icon must be the header emblem (header) or the browser-tab icon (tab).")
  return kind


def kind_of_picture(start: bytes) -> str | None:
  """The extension that fits a file's first bytes, or None when it is none of the pictures taken."""
  if start.startswith(b"\x89PNG\r\n\x1a\n"):
    return ".png"
  if start.startswith(b"\xff\xd8\xff"):
    return ".jpg"
  if start[:4] == b"RIFF" and start[8:12] == b"WEBP":
    return ".webp"
  if start[:6] in (b"GIF87a", b"GIF89a"):
    return ".gif"
  if start[:4] == b"\x00\x00\x01\x00":
    return ".ico"
  if b"<svg" in start.lower():
    return ".svg"
  return None


def check_file(path: Path, original_name: str) -> str:
  """The extension to keep the file under, after checking its size and what it really is (by its first
  bytes). A picture whose name has the wrong extension (a JPEG saved as logo.png, say) is kept under the
  extension of what it really is, as a picture viewer would open it."""
  extension = Path(original_name).suffix.lower()
  extension = ".jpg" if extension == ".jpeg" else extension
  if extension not in TYPES:
    raise IconProblem("The icon must be a PNG, JPEG, WebP, GIF, ICO or SVG file.")
  size = path.stat().st_size
  if size == 0:
    raise IconProblem("The icon file is empty.")
  if size > MAX_BYTES:
    raise IconProblem(f"The icon is larger than {MAX_BYTES // 1024} KB.")
  with open(path, "rb") as file:
    start = file.read(4096)
  actual = kind_of_picture(start)
  if actual is None:
    raise IconProblem("The file is not a PNG, JPEG, WebP, GIF, ICO or SVG picture (its contents are not one).")
  return actual


def current(kind: str, brand: str | None = None) -> tuple[Path, str] | None:
  """The uploaded icon of that kind and its media type, or None while the site's own icon is used."""
  _check_kind(kind)
  folder = folder_for(brand)
  for extension, media_type in TYPES.items():
    path = folder / f"{kind}{extension}"
    if path.is_file():
      return path, media_type
  return None


def save(kind: str, path: Path, original_name: str, brand: str | None = None) -> dict:
  """Replaces the icon of that kind with the uploaded file (copied under a temporary name, then renamed)."""
  _check_kind(kind)
  extension = check_file(path, original_name)
  folder = folder_for(brand)
  folder.mkdir(parents=True, exist_ok=True)
  temporary = folder / f".{kind}{extension}.new"
  shutil.copyfile(path, temporary)
  remove(kind, brand)
  temporary.replace(folder / f"{kind}{extension}")
  return describe(brand=brand)[kind]


def remove(kind: str, brand: str | None = None) -> None:
  """Goes back to the site's own icon of that kind (for a brand: to the site's icon, or the site's own)."""
  _check_kind(kind)
  folder = folder_for(brand)
  for extension in TYPES:
    (folder / f"{kind}{extension}").unlink(missing_ok=True)


def describe(with_data: bool = False, brand: str | None = None) -> dict:
  """Each kind: None for the site's own icon, else its media type, size and version (and, for the admin
  screen's preview, the picture as a data: address)."""
  result = {}
  for kind in KINDS:
    found = current(kind, brand)
    if found is None:
      result[kind] = None
      continue
    path, media_type = found
    stat = path.stat()
    entry = {"media_type": media_type, "size": stat.st_size, "version": int(stat.st_mtime)}
    if with_data:
      entry["data_uri"] = f"data:{media_type};base64,{base64.b64encode(path.read_bytes()).decode('ascii')}"
    result[kind] = entry
  return result


def public_paths(brand: str | None = None) -> dict:
  """For GET /site-settings: the address of each replaced icon on the service, or None for the site's own. For a
  brand, its own icon where it has one, else the site's."""
  paths = {
    f"{kind}_icon": f"/site-icon/{kind}?v={entry['version']}" if entry else None
    for kind, entry in describe().items()
  }
  if brand is not None:
    for kind, entry in describe(brand=brand).items():
      if entry:
        paths[f"{kind}_icon"] = f"/site-icon/{kind}?site={brand}&v={entry['version']}"
  return paths
