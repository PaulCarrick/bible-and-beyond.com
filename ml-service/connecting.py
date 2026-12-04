"""Connecting (added 2026-12-04 at the owner's request): connections (ways visitors can get help or connect with others: a
recovery group, a crisis line, a church, a ministry), listed on the public Connect page and set on the Drupal "Connecting" page. Kept in connecting_items (migration 100).

Each connection has a name, a description written in the admin editor (cleaned HTML with a plain-text copy, as the
signatures and tasks keep theirs: formatted_text.clean), an http(s) link (external_sites.check_address, so a link can
never run script), its place in the list (Up and Down) and whether visitors see it.
"""

from external_sites import ExternalSiteProblem, check_address
from formatted_text import FormattedTextProblem, clean, one_line
from search import connect

NAME_LIMIT = 200
MAX_ITEMS = 200

COLUMNS = "id, name, description_html, description_text, address, position, is_shown, created_by, created_at, updated_at"


class ConnectingProblem(Exception):
  """A connection cannot be kept; the text says why and is fit to show the administrator."""


def _describe(row) -> dict:
  return {
    "id": row[0], "name": row[1], "description_html": row[2], "description_text": row[3], "address": row[4],
    "position": row[5], "is_shown": row[6], "created_by": row[7], "created_at": row[8].isoformat(),
    "updated_at": row[9].isoformat(),
  }


def _check(details) -> tuple[str, dict, str, bool]:
  if not isinstance(details, dict):
    raise ConnectingProblem("The connection could not be read.")
  try:
    name = one_line(details.get("name"), "name", NAME_LIMIT)
    description = clean(details.get("description"), "description", False)
  except FormattedTextProblem as problem:
    raise ConnectingProblem(str(problem)) from problem
  try:
    address = check_address(details.get("address"), "link")
  except ExternalSiteProblem as problem:
    raise ConnectingProblem(str(problem).replace("such as https://read.amazon.com", "such as https://www.celebraterecovery.com")) from problem
  shown = details.get("is_shown", True) not in (False, 0, "0", "", "false")
  return name, description, address, shown


def _renumber(connection) -> None:
  connection.execute(
    """UPDATE connecting_items SET position = ordered.number
    FROM (SELECT id, row_number() OVER (ORDER BY position, id) AS number FROM connecting_items) AS ordered
    WHERE connecting_items.id = ordered.id AND connecting_items.position <> ordered.number"""
  )


def list_items() -> list[dict]:
  with connect() as connection:
    rows = connection.execute(f"SELECT {COLUMNS} FROM connecting_items ORDER BY position, id").fetchall()
  return [_describe(row) for row in rows]


def list_public_items() -> list[dict]:
  """The connections visitors see, in order: name, description (HTML) and link only."""
  with connect() as connection:
    rows = connection.execute(
      "SELECT id, name, description_html, address FROM connecting_items WHERE is_shown ORDER BY position, id"
    ).fetchall()
  return [{"id": row[0], "name": row[1], "description_html": row[2], "address": row[3]} for row in rows]


def get_item(item_id: int) -> dict:
  with connect() as connection:
    row = connection.execute(f"SELECT {COLUMNS} FROM connecting_items WHERE id = %s", (item_id,)).fetchone()
  if row is None:
    raise ConnectingProblem("That connection was not found. It may have been deleted.")
  return _describe(row)


def create_item(details, created_by: str) -> dict:
  name, description, address, shown = _check(details)
  with connect() as connection:
    if connection.execute("SELECT count(*) FROM connecting_items").fetchone()[0] >= MAX_ITEMS:
      raise ConnectingProblem(f"There can be up to {MAX_ITEMS} connections. Delete one first.")
    row = connection.execute(
      f"""INSERT INTO connecting_items (name, description_html, description_text, address, is_shown, created_by, position)
      VALUES (%s, %s, %s, %s, %s, %s, (SELECT coalesce(max(position), 0) + 1 FROM connecting_items)) RETURNING {COLUMNS}""",
      (name, description["html"], description["text"], address, shown, " ".join((created_by or "").split())[:NAME_LIMIT]),
    ).fetchone()
  return _describe(row)


def update_item(item_id: int, details) -> dict:
  name, description, address, shown = _check(details)
  with connect() as connection:
    row = connection.execute(
      f"""UPDATE connecting_items SET name = %s, description_html = %s, description_text = %s, address = %s,
      is_shown = %s, updated_at = now() WHERE id = %s RETURNING {COLUMNS}""",
      (name, description["html"], description["text"], address, shown, item_id),
    ).fetchone()
  if row is None:
    raise ConnectingProblem("That connection was not found. It may have been deleted.")
  return _describe(row)


def delete_item(item_id: int) -> dict:
  with connect() as connection:
    row = connection.execute(f"DELETE FROM connecting_items WHERE id = %s RETURNING {COLUMNS}", (item_id,)).fetchone()
    if row is None:
      raise ConnectingProblem("That connection was not found. It may have been deleted.")
    _renumber(connection)
  return _describe(row)


def move_item(item_id: int, direction: str) -> dict:
  """Up or down one place; at the top or the foot it stays."""
  if direction not in ("up", "down"):
    raise ConnectingProblem("Move it up or down.")
  with connect() as connection:
    _renumber(connection)
    row = connection.execute("SELECT position FROM connecting_items WHERE id = %s", (item_id,)).fetchone()
    if row is None:
      raise ConnectingProblem("That connection was not found. It may have been deleted.")
    other = connection.execute(
      "SELECT id, position FROM connecting_items WHERE position = %s", (row[0] - 1 if direction == "up" else row[0] + 1,)
    ).fetchone()
    if other is not None:
      connection.execute("UPDATE connecting_items SET position = %s WHERE id = %s", (other[1], item_id))
      connection.execute("UPDATE connecting_items SET position = %s WHERE id = %s", (row[0], other[0]))
  return get_item(item_id)


def reorder_items(ids) -> list[dict]:
  """Puts the connections in the order given (the admin page's drag and drop): ids must name every connection once."""
  if not isinstance(ids, list) or not all(isinstance(item_id, int) and not isinstance(item_id, bool) for item_id in ids):
    raise ConnectingProblem("The new order could not be read.")
  with connect() as connection:
    existing = {row[0] for row in connection.execute("SELECT id FROM connecting_items").fetchall()}
    if len(ids) != len(set(ids)) or set(ids) != existing:
      raise ConnectingProblem("The list changed while you were ordering it. Please reload the page and try again.")
    for position, item_id in enumerate(ids, start=1):
      connection.execute("UPDATE connecting_items SET position = %s WHERE id = %s AND position <> %s", (position, item_id, position))
  return list_items()
