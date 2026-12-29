"""My groups/teams, in the account menu (the owner's request, 2026-12-29: "For normal members it will simply show a
list of the groups/teams that they are in. For Group/Team Leaders the group will be a link that opens up and overlay
popup. It will be a list of the members ... Icon (Clicking shows the full picture), Name, Email Address, Phone,
Birthday, Anniversary ... this will ONLY be available to the leader").

list_groups gives a member the names of the groups and teams they are in or lead, and nothing about anyone else.
list_members and member_picture answer only a leader of that very group (group_leaders.led_group_ids, asked each time);
anyone else gets the same "not found" as for a group that does not exist.

Birthdays and anniversaries are given with the year (the owner's request, the same day); one before 1900, which
stands for a year that is not known, is given as the month and the day only.
Closed accounts are left out, as in every other list. Nothing here is logged."""

from datetime import date

import groups
import people_pictures
import pii
import planning_center_details
from group_leaders import led_group_ids
from search import connect


class GroupNotFound(Exception):
  """The group, or the person in it, is not one this member may see; the words are safe to show them."""


def list_groups(user_id: int) -> list[dict]:
  """The groups and teams the member is in or leads, by name: [{id, name, kind ("group" or "team"), is_leader}].
  A leader need not be a member of the group."""
  with connect() as connection:
    led = set(led_group_ids(connection, user_id))
    rows = connection.execute(
      f"""
      SELECT g.id, {groups.shown_name("g")}, g.kind FROM member_groups g
      WHERE g.id = ANY(%s) OR EXISTS (SELECT 1 FROM group_members m WHERE m.group_id = g.id AND m.user_id = %s)
      """,
      (sorted(led), user_id),
    ).fetchall()
  found = [
    {"id": group_id, "name": name, "kind": kind, "is_leader": group_id in led} for group_id, name, kind in rows
  ]
  return sorted(found, key=lambda group: (group["name"].casefold(), group["id"]))


def _long_date(stored: str) -> str:
  """"March 4, 1980" of a stored "1980-03-04"; "March 4" when the year is before EARLIEST_YEAR (not known); "" for
  none, or for a value that is not a date."""
  try:
    day = date.fromisoformat(stored)
  except ValueError:
    return ""
  year = f", {day.year}" if day.year >= planning_center_details.EARLIEST_YEAR else ""
  return f"{day:%B} {day.day}{year}"


def _check_leader(connection, user_id: int, group_id: int) -> None:
  if group_id not in led_group_ids(connection, user_id):
    raise GroupNotFound("That group was not found.")


def list_members(user_id: int, group_id: int) -> list[dict]:
  """The members of a group the member leads, by name: [{id (of the membership), name, email, phone, birthday,
  anniversary, picture (a small one as a data: address, or None), has_photo (whether a larger one may be shown)}],
  with "" for what is not known. A person without an account (a contact) has only the name, email address and phone
  typed for them. The phone is the account's phone, else its texting or login number."""
  with connect() as connection:
    _check_leader(connection, user_id, group_id)
    rows = connection.execute(
      """
      SELECT m.id, m.user_id, m.name, m.email, m.phone, trim(concat_ws(' ', u.first_name, u.last_name)),
             u.email, u.phone, u.sms_number, u.login_phone, u.birthday, u.anniversary
      FROM group_members m LEFT JOIN users u ON u.id = m.user_id
      WHERE m.group_id = %s AND u.disabled_at IS NULL
      """,
      (group_id,),
    ).fetchall()
  pictures = people_pictures.small([row[1] for row in rows if row[1] is not None])
  members = []
  for (member_id, account_id, contact_name, contact_email, contact_phone, account_name, account_email,
       phone, texting_number, login_phone, birthday, anniversary) in rows:
    is_contact = account_id is None
    numbers = (contact_phone,) if is_contact else (phone, texting_number, login_phone)
    details = planning_center_details.describe(birthday, anniversary, None)
    picture = pictures.get(str(account_id), {})
    members.append({
      "id": member_id,
      "name": ((contact_name if is_contact else account_name) or "").strip() or "A member",
      "email": pii.decrypt(contact_email if is_contact else account_email) or "",
      "phone": next((number for number in map(pii.decrypt, numbers) if number), ""),
      "birthday": _long_date(details["birthday"]),
      "anniversary": _long_date(details["anniversary"]),
      "picture": picture.get("picture"),
      "has_photo": bool(picture.get("photo")),
    })
  return sorted(members, key=lambda member: (member["name"].casefold(), member["id"]))


def member_picture(user_id: int, group_id: int, member_id: int) -> dict:
  """{"path", "media_type"} of the full picture of someone in a group the member leads (people_pictures.photo)."""
  with connect() as connection:
    _check_leader(connection, user_id, group_id)
    row = connection.execute(
      """
      SELECT u.id FROM group_members m JOIN users u ON u.id = m.user_id
      WHERE m.id = %s AND m.group_id = %s AND u.disabled_at IS NULL
      """,
      (member_id, group_id),
    ).fetchone()
  if row is None:
    raise GroupNotFound("That person was not found.")
  try:
    return people_pictures.photo(row[0])
  except people_pictures.PictureProblem as problem:
    raise GroupNotFound(str(problem)) from problem
