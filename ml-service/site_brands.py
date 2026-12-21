"""Branding by the address a visitor came from (added 2026-12-21 at the owner's request).

bible.orcas.church and community.orcas.church are aliases of freestudy.bible, not separate sites: nginx redirects
every request on them to the same path on freestudy.bible with ?site=<marker> added (the path and query kept), and
the page keeps that marker in the address of every page it shows, so a reload, Back, a bookmark or a shared link
keeps the branding. Logins stay shared, since it is all one site on one address.

A brand (table site_brands, migration 147) has a title (required) and, optionally, a tagline, a welcome paragraph,
a footer line and its own header and tab icons (site_icons.py, brand=<marker>). Whatever it leaves empty is the
site's own from Site settings; with no welcome paragraph of its own the site's is used with the site's name in it
changed to the brand's. freestudy.bible with no marker, or with one no brand has, looks exactly as before.

Drupal's "Site addresses" page (under System) runs scripts/manage_site_brands.py, which calls these functions.
"""

import re
from html import escape

import site_icons
from formatted_text import FormattedTextProblem, one_line
from search import connect

MARKER = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
TITLE_LIMIT = 60
TAGLINE_LIMIT = 120
COPYRIGHT_LIMIT = 300
ADDRESSES_LIMIT = 500
MAX_BRANDS = 50

COLUMNS = "marker, addresses, title, tagline, welcome_html, copyright_text, created_by, created_at, updated_at"


class BrandProblem(Exception):
  """A brand cannot be kept; the text says why and is fit to show the administrator."""


def _describe(row, with_icons: bool = False) -> dict:
  brand = {
    "marker": row[0], "addresses": row[1], "title": row[2], "tagline": row[3], "welcome_html": row[4],
    "copyright": row[5], "created_by": row[6], "created_at": row[7].isoformat(), "updated_at": row[8].isoformat(),
  }
  brand["icons"] = site_icons.describe(with_data=with_icons, brand=row[0])
  return brand


def check_marker(value) -> str:
  """The marker in ?site=: 1 to 40 lower-case letters, digits and hyphens, starting with a letter or digit."""
  marker = value.strip().lower() if isinstance(value, str) else ""
  if not MARKER.match(marker):
    raise BrandProblem(
      "The marker must be 1 to 40 lower-case letters, digits and hyphens, starting with a letter or digit, "
      "such as community."
    )
  return marker


def _optional_line(value, what: str, limit: int) -> str | None:
  """A line that may be left empty (None: the site's own is used)."""
  if value is None or (isinstance(value, str) and not value.strip()):
    return None
  try:
    return one_line(value, what, limit)
  except FormattedTextProblem as problem:
    raise BrandProblem(str(problem)) from problem


def _welcome(value) -> str | None:
  """The welcome paragraph as cleaned HTML, or None when it has no words (the site's own is then used)."""
  from site_settings import SettingsProblem, clean_welcome

  if value is None:
    return None
  if isinstance(value, dict):
    html = value.get("html") if isinstance(value.get("html"), str) else value.get("text")
  else:
    html = value
  if not isinstance(html, str) or not re.sub(r"<[^>]*>|&nbsp;|\s", "", html):
    return None
  try:
    return clean_welcome(value if isinstance(value, dict) else {"html": value})
  except SettingsProblem as problem:
    raise BrandProblem(str(problem)) from problem


def _check(details: dict) -> dict:
  if not isinstance(details, dict):
    raise BrandProblem("The site address could not be read.")
  try:
    title = one_line(details.get("title"), "name shown in the header", TITLE_LIMIT)
  except FormattedTextProblem as problem:
    raise BrandProblem(str(problem)) from problem
  addresses = details.get("addresses") or ""
  if not isinstance(addresses, str):
    raise BrandProblem("The addresses could not be read.")
  addresses = ", ".join(part for part in re.split(r"[\s,]+", addresses.strip()) if part)
  if len(addresses) > ADDRESSES_LIMIT:
    raise BrandProblem(f"The addresses can be at most {ADDRESSES_LIMIT} characters.")
  return {
    "addresses": addresses,
    "title": title,
    "tagline": _optional_line(details.get("tagline"), "tagline", TAGLINE_LIMIT),
    "welcome_html": _welcome(details.get("welcome")),
    "copyright_text": _optional_line(details.get("copyright"), "footer line", COPYRIGHT_LIMIT),
  }


def list_brands() -> list[dict]:
  with connect() as connection:
    rows = connection.execute(f"SELECT {COLUMNS} FROM site_brands ORDER BY marker").fetchall()
  return [_describe(row) for row in rows]


def get_brand(marker: str, with_icons: bool = False) -> dict:
  marker = check_marker(marker)
  with connect() as connection:
    row = connection.execute(f"SELECT {COLUMNS} FROM site_brands WHERE marker = %s", (marker,)).fetchone()
  if row is None:
    raise BrandProblem("That site address was not found. It may have been deleted.")
  return _describe(row, with_icons)


def create_brand(details: dict, created_by: str) -> dict:
  marker = check_marker(details.get("marker") if isinstance(details, dict) else None)
  values = _check(details)
  with connect() as connection:
    if connection.execute("SELECT count(*) FROM site_brands").fetchone()[0] >= MAX_BRANDS:
      raise BrandProblem(f"There can be up to {MAX_BRANDS} site addresses. Delete one first.")
    if connection.execute("SELECT 1 FROM site_brands WHERE marker = %s", (marker,)).fetchone():
      raise BrandProblem(f"The marker {marker} is already used. Choose another.")
    row = connection.execute(
      f"""INSERT INTO site_brands (marker, addresses, title, tagline, welcome_html, copyright_text, created_by)
      VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING {COLUMNS}""",
      (marker, values["addresses"], values["title"], values["tagline"], values["welcome_html"],
       values["copyright_text"], " ".join((created_by or "").split())[:200]),
    ).fetchone()
  # Icons left by a brand of the same marker deleted before are never picked up.
  return _describe(row)


def update_brand(marker: str, details: dict) -> dict:
  marker = check_marker(marker)
  values = _check(details)
  with connect() as connection:
    row = connection.execute(
      f"""UPDATE site_brands SET addresses = %s, title = %s, tagline = %s, welcome_html = %s, copyright_text = %s,
      updated_at = now() WHERE marker = %s RETURNING {COLUMNS}""",
      (values["addresses"], values["title"], values["tagline"], values["welcome_html"], values["copyright_text"],
       marker),
    ).fetchone()
  if row is None:
    raise BrandProblem("That site address was not found. It may have been deleted.")
  return _describe(row)


def delete_brand(marker: str) -> dict:
  marker = check_marker(marker)
  with connect() as connection:
    row = connection.execute(f"DELETE FROM site_brands WHERE marker = %s RETURNING {COLUMNS}", (marker,)).fetchone()
  if row is None:
    raise BrandProblem("That site address was not found. It may have been deleted.")
  brand = _describe(row)
  site_icons.remove_brand(marker)
  return brand


def _find(marker) -> tuple | None:
  """The brand's row for a marker from a visitor's address, or None (no marker, a bad one or no such brand)."""
  if not isinstance(marker, str) or not MARKER.match(marker):
    return None
  try:
    with connect() as connection:
      return connection.execute(
        "SELECT marker, title, tagline, welcome_html, copyright_text FROM site_brands WHERE marker = %s", (marker,)
      ).fetchone()
  except Exception:  # A missing table or a database problem never stops the site settings: no branding then.
    return None


def branded_settings(settings: dict, marker) -> dict:
  """The public site settings (site_settings.get_public_settings plus the icon addresses) for a visitor who came
  with ?site=<marker>. Unchanged, with "site": None and "tagline": None, when there is no such brand."""
  row = _find(marker)
  if row is None:
    return {**settings, "site": None, "tagline": None}
  marker, title, tagline, welcome_html, copyright_text = row
  base_title = settings.get("title") or ""
  if welcome_html is None:
    welcome_html = settings.get("welcome_html") or ""
    if base_title:
      welcome_html = welcome_html.replace(escape(base_title, quote=False), escape(title, quote=False))
  return {
    **settings,
    **site_icons.public_paths(marker),
    "site": marker,
    "title": title,
    "tagline": tagline,
    "welcome_html": welcome_html,
    "copyright": settings.get("copyright", "") if copyright_text is None else copyright_text,
  }
