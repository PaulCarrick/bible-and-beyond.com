"""Birthday, anniversary, postal address and membership from Planning Center People (2026-12-05, the owner's request: "Yes, import
them"; "check the data to see if it changes during a sync, not just existence").

The Planning Center sync (planning_center_sync.py) gives each account the values Planning Center has now
(from_person), compares them with what the account holds (update), and writes only what differs, a value taken
away in Planning Center included. Planning Center is where they are changed: the site only shows them (My account,
and the Site users Edit page; describe). They are personal, so the columns hold them encrypted (pii.py; migration
107): the dates as ISO text, the address as JSON. Encryption is randomized, so stored values are decrypted to be
compared.

An account not connected to Planning Center has no one to keep them, so there they are typed in by hand (the owner's
rule, 2026-12-05: "Only read only on the form if the account is connected"): set_by_hand, from My account
(PUT /account/details) and the Site users Edit page (scripts/manage_users.py details). It refuses a connected
account.

Membership (2026-12-16, the owner's request: "Only on site users not my account"): Planning Center's free-text
membership ("Member", "Regular Attender" ...), kept encrypted in users.planning_center_membership (migration 116). The
sync keeps it current like the others; it is never typed in by hand, and only the Site users page shows it
(site_users.py), so describe leaves it out."""

import json
import re
from datetime import date, datetime

import pii
import planning_center
from search import connect

MEMBERSHIP_LIMIT = 100
ADDRESS_FIELDS = ("street_line_1", "street_line_2", "city", "state", "zip", "country_code")
FIELD_LIMIT = 200
CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f]")
EARLIEST_YEAR = 1900


class DetailsProblem(Exception):
  """The values cannot be saved; the text says why and is fit to show. status_code: the HTTP status to answer."""

  def __init__(self, message: str, status_code: int = 400):
    super().__init__(message)
    self.status_code = status_code


def _date(text) -> str:
  """An ISO date, or "" when Planning Center gives none or something that is not a date."""
  try:
    return date.fromisoformat(str(text or "").strip()[:10]).isoformat()
  except ValueError:
    return ""


def _address(addresses: list[dict]) -> dict | None:
  """The main address, else the home one, else the first; only its postal fields, trimmed; None without one."""
  if not addresses:
    return None
  chosen = next(
    (each for each in addresses if each.get("primary")),
    next((each for each in addresses if (each.get("location") or "").casefold() == "home"), addresses[0]),
  )
  fields = {name: str(chosen.get(name) or "").strip()[:FIELD_LIMIT] for name in ADDRESS_FIELDS}
  return street_first(fields) if any(fields.values()) else None


def street_first(fields: dict) -> dict:
  """The address with its street on line 1: a street given only on line 2 (as some Planning Center records have
  it) is moved up, so forms filled with street_line_1 get it."""
  if not fields.get("street_line_1") and fields.get("street_line_2"):
    return {**fields, "street_line_1": fields["street_line_2"], "street_line_2": ""}
  return fields


def _membership(text) -> str:
  """Planning Center's membership on one line, trimmed ("" for none)."""
  return " ".join(CONTROL_CHARACTERS.sub(" ", str(text or "")).split())[:MEMBERSHIP_LIMIT]


def from_person(person: dict, addresses: list[dict]) -> dict:
  """{birthday, anniversary, address, membership} as Planning Center has them now ("" and None for none)."""
  return {
    "birthday": _date(person.get("birthdate")),
    "anniversary": _date(person.get("anniversary")),
    "address": _address(addresses),
    "membership": _membership(person.get("membership")),
  }


def membership(stored: str | None) -> str:
  """The stored membership, decrypted ("" for none). For the Site users page only."""
  return pii.decrypt(stored) or ""


def describe(birthday: str | None, anniversary: str | None, postal_address: str | None) -> dict:
  """The stored columns, decrypted: {birthday, anniversary ("" for none), address (dict or None)}."""
  text = pii.decrypt(postal_address) or ""
  try:
    address = json.loads(text) if text else None
  except ValueError:
    address = None
  return {
    "birthday": pii.decrypt(birthday) or "",
    "anniversary": pii.decrypt(anniversary) or "",
    "address": address if isinstance(address, dict) else None,
  }


def update(user_id: int, wanted: dict, from_planning_center: bool = True) -> list[str]:
  """Writes the values that differ from the account's; answers which changed (birthday, anniversary, address, and
  membership when wanted has it: a change by hand never touches it).
  from_planning_center: the sync's copy (planning_center_details_at is set), not a change by hand."""
  with connect() as connection:
    row = connection.execute(
      "SELECT birthday, anniversary, postal_address, planning_center_membership FROM users WHERE id = %s", (user_id,)
    ).fetchone()
    if not row:
      return []
    held = {**describe(*row[:3]), "membership": membership(row[3])}
    names = ("birthday", "anniversary", "address") + (("membership",) if "membership" in wanted else ())
    changed = [name for name in names if (held[name] or None) != (wanted.get(name) or None)]
    columns = {
      "birthday": "birthday", "anniversary": "anniversary", "address": "postal_address",
      "membership": "planning_center_membership",
    }
    for name in changed:
      value = wanted.get(name)
      if name == "address":
        value = json.dumps(value, sort_keys=True) if value else None
      connection.execute(
        f"UPDATE users SET {columns[name]} = %s WHERE id = %s", (pii.encrypt(value) if value else None, user_id)
      )
    if from_planning_center:
      connection.execute("UPDATE users SET planning_center_details_at = now() WHERE id = %s", (user_id,))
  return changed


def keep_created_at(user_id: int, created_at) -> None:
  """When the connected person was added to Planning Center (People's created_at; the owner's request, 2026-12-22),
  for "Planning Center Setup Date" on the Site users page. The sync gives it for every connected account, unchanged
  ones too, so those connected before it was kept get it at the next sync. Written only when it differs."""
  try:
    moment = datetime.fromisoformat(str(created_at or ""))
  except ValueError:
    return
  with connect() as connection:
    connection.execute(
      """UPDATE users SET planning_center_created_at = %s
      WHERE id = %s AND planning_center_created_at IS DISTINCT FROM %s""",
      (moment, user_id, moment),
    )


def _checked_date(label: str, text: str, today: date) -> str:
  text = (text or "").strip()
  if not text:
    return ""
  try:
    day = date.fromisoformat(text)
  except ValueError:
    raise DetailsProblem(f"The {label} must be a date, such as 1961-05-04.") from None
  if day.year < EARLIEST_YEAR or day > today:
    raise DetailsProblem(f"The {label} must be a date between {EARLIEST_YEAR} and today.")
  return day.isoformat()


def set_by_hand(user_id: int, birthday: str, anniversary: str, address: dict | None, today: date | None = None) -> list[str]:
  """Saves what was typed for an account not connected to Planning Center (or any account while Planning Center is
  not set up): dates as YYYY-MM-DD or "" for none, the
  address's fields (all empty: none). Answers which changed. Refuses a connected account (Planning Center keeps its
  values) and anything that is not a date or a line of text."""
  today = today or date.today()
  with connect() as connection:
    row = connection.execute("SELECT planning_center_person_id FROM users WHERE id = %s", (user_id,)).fetchone()
  if not row:
    raise DetailsProblem("There is no such account.", 404)
  # Without Planning Center set up (its token not saved; the owner's rule, 2026-12-19: the site works without it),
  # a connection from before keeps nothing there, so the details are typed here like anyone's.
  if row[0] and planning_center.is_configured():
    raise DetailsProblem(
      "This account is connected to Planning Center, so its birthday, anniversary and address are kept there.", 409
    )
  fields = {}
  for name in ADDRESS_FIELDS:
    value = str((address or {}).get(name) or "").strip()
    if len(value) > FIELD_LIMIT or CONTROL_CHARACTERS.search(value):
      raise DetailsProblem(f"Each part of the address must be one line of at most {FIELD_LIMIT} characters.")
    fields[name] = value
  wanted = {
    "birthday": _checked_date("birthday", birthday, today),
    "anniversary": _checked_date("anniversary", anniversary, today),
    "address": street_first(fields) if any(fields.values()) else None,
  }
  return update(user_id, wanted, from_planning_center=False)


def one_line(address: dict | None) -> str:
  """"12 Main St, Apt 3, Eastsound, WA 98245" ("" for none)."""
  if not address:
    return ""
  place = " ".join(part for part in (address.get("state"), address.get("zip")) if part)
  parts = [address.get("street_line_1"), address.get("street_line_2"), address.get("city"), place]
  country = address.get("country_code") or ""
  if country and country.upper() != "US":
    parts.append(country)
  return ", ".join(part for part in parts if part)
