"""Filling in a form with what the site knows about the member (added 2026-12-17 at the owner's request).

A PDF field whose name is one of the member's details (MEMBER_FIELDS: first_name, last_name, full_name, username,
email, phone, birthday, anniversary and the address parts street_line_1, street_line_2, city, state, zip,
country_code) starts filled in with it, on My forms (my_forms.fields gives the values, and the page puts them in the
PDF) and in a copy downloaded while logged in (public_forms.download). The names are matched as they are, in any
case, with no prefix (the owner's choice: the forms are named to match). full_name is the first and last name. The
member can still change any of them before sending the form in.

Only text boxes and lists are filled in, never a checkbox, a radio button or a read-only box (the church's own), and
a list only with one of its own choices (a state written "Washington" chooses "WA" when that is how the list says it).
Administrators' fields, such as the Planning Center membership, are never offered. Birthdays and anniversaries are
written YYYY-MM-DD, as they are kept. A box that takes only so many characters (the PDF's /MaxLen) gets a phone
number written shorter, "(360) 555-1234" or its digits, rather than cut off (fitted).
"""

import planning_center_details
import pii
from search import connect

MEMBER_FIELDS = (
  "first_name", "last_name", "full_name", "username", "email", "phone", "birthday", "anniversary",
  *planning_center_details.ADDRESS_FIELDS,
)


def member_values(user_id: int) -> dict[str, str]:
  """The member's details by MEMBER_FIELDS name, "" for any the account does not have ({} for no open account)."""
  with connect() as connection:
    row = connection.execute(
      """SELECT first_name, last_name, username, email, phone, login_phone, birthday, anniversary, postal_address
      FROM users WHERE id = %s AND disabled_at IS NULL""",
      (user_id,),
    ).fetchone()
  if row is None:
    return {}
  first_name, last_name, username = (row[0] or "").strip(), (row[1] or "").strip(), (row[2] or "").strip()
  details = planning_center_details.describe(row[6], row[7], row[8])
  address = details["address"] or {}
  values = {
    "first_name": first_name,
    "last_name": last_name,
    "full_name": " ".join(part for part in (first_name, last_name) if part),
    "username": username,
    "email": pii.decrypt(row[3]) or "",
    # An account that logs in with its phone may keep the number only as its login.
    "phone": pii.decrypt(row[4]) or pii.decrypt(row[5]) or "",
    "birthday": details["birthday"],
    "anniversary": details["anniversary"],
  }
  for name in planning_center_details.ADDRESS_FIELDS:
    values[name] = str(address.get(name) or "").strip()
  return values


def _choice(field: dict, value: str) -> str | None:
  """The list's own value for value (matched against its values, then the words it shows, in any case), or value
  itself for a list that takes typing; None when it has no such choice."""
  options = [str(option) for option in field.get("options") or []]
  labels = [str(label) for label in field.get("labels") or []]
  wanted = value.casefold()
  for index, option in enumerate(options):
    if option.casefold() == wanted or (index < len(labels) and labels[index].casefold() == wanted):
      return option
  return value if field.get("editable") or not options else None


def fitted(name: str, value: str, max_length) -> str:
  """value for a box that takes at most max_length characters (None or 0 for any number): a phone number too long
  as "+1 (360) 555-1234" is written "(360) 555-1234", then as its digits; anything else is left as it is."""
  try:
    most = int(max_length or 0)
  except (TypeError, ValueError):
    most = 0
  if most <= 0 or len(value) <= most or name.strip().casefold() != "phone":
    return value
  digits = "".join(character for character in value if character.isdigit())
  if len(digits) == 11 and digits.startswith("1"):
    digits = digits[1:]
  shorter = [f"({digits[:3]}) {digits[3:6]}-{digits[6:]}", f"{digits[:3]}-{digits[3:6]}-{digits[6:]}"] \
    if len(digits) == 10 else []
  for each in shorter + [digits]:
    if each and len(each) <= most:
      return each
  return value


def values_for(fields: list[dict], member: dict[str, str], read_only: set[str] | frozenset = frozenset(),
               max_lengths: dict[str, int] | None = None) -> dict[str, str]:
  """{field name: value} for the form's fields (api_forms.read_fields) named after one of the member's details,
  each fitted to its box's max_lengths."""
  values = {}
  for field in fields:
    name = field["name"]
    key = name.strip().casefold()
    if key not in MEMBER_FIELDS or name in read_only or field.get("type") not in ("text", "choice"):
      continue
    value = member.get(key, "")
    if not value:
      continue
    if field["type"] == "choice":
      value = _choice(field, value)
      if value is None:
        continue
    values[name] = fitted(name, value, (max_lengths or {}).get(name))
  return values


def for_member(fields: list[dict], user_id: int, read_only: set[str] | frozenset = frozenset(),
               max_lengths: dict[str, int] | None = None) -> dict[str, str]:
  """values_for with the member's own details."""
  if not any(field["name"].strip().casefold() in MEMBER_FIELDS for field in fields):
    return {}
  return values_for(fields, member_values(user_id), read_only, max_lengths)
