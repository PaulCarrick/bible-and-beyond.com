"""Groups (added 2026-11-16 at the owner's request, a deacon: "a page called groups that permits me to add, edit
and remove users, permits me to email/sms a message to all members (based on their preferences; no image), send
them a bible verse card (with image) or a message with one of the image backgrounds (randomly selected)").

The Drupal "Groups" page runs scripts/manage_groups.py, which calls this. A group belongs to the Drupal user who
made it (owner_uid; Drupal decides who may see which: a Group leader only their own, a Website administrator all).

Members are added by email address:
- an address with a site account makes an **account member**: they get the group's messages the way they chose
  on My account (email, text or both; texts only if they agreed to them, sms.deliver), once their address is
  confirmed;
- any other address makes a **contact**, with the name (and a phone, for the leader's reference) typed in: they
  get email only, since nobody has their agreement to texts.

Three kinds of message go to every member who has not stopped them:
- **message**: a subject and words; by email and text as above, no picture;
- **verse**: a random well-known verse as a picture card (message_cards.py), previewed first (preview_verse) and
  sent as previewed: the picture in the email (the verse a link to it on the site) and as a picture text (MMS);
- **picture**: the leader's own words written over a random verse a day picture, previewed first
  (preview_picture), sent the same way.

Every email has the leader's address as Reply-To, so replies go to them, and a stop link (and one-click header)
that stops that member's messages from that group only (the devotionals' unsubscribe endpoint handles it).
**No member's address is ever shown** (the owner's request, 2026-11-16: "the recipients of all emails should be
on the bcc ... the leader can be the visible send to"): each email's To is the leader (the site's own address
if the leader has none) and the member is only its hidden recipient (send_email's recipients, the SMTP envelope;
there is no Bcc header to leak). Each member still gets their own copy, so their stop link is theirs alone. The
leader gets one copy of each send, marked as theirs, with how many it went to. What
was sent is kept in group_messages with counts; since 2026-11-18 (the owner's request: "an exact copy of the
email sent (to, bcc, subject, contents)") group_message_copies also keeps the email as it went out, with the
addresses it was emailed to (keep_copy, get_copy).
"""

import logging
import random
import re
import secrets
import time
from email.message import EmailMessage

import day_cards
import email_copies
import message_cards
import pii
import sms
import verse_a_day
from accounts import AccountProblem, normalize_email, site_link
from birthday_reminders import is_timezone
from html import escape

from contact import CONTROL_CHARACTERS, ContactProblem, FormattedCleaner, MailUnavailable, check_rich_text, load_mail_settings, send_email
from search import connect
from site_settings import get_public_settings

logger = logging.getLogger("groups")

NAME_LIMIT = 200
DESCRIPTION_LIMIT = 2_000
# The Description (headline): one line, the title of the group's sign-up sheet.
HEADLINE_LIMIT = 120
SUBJECT_LIMIT = 200
MESSAGE_LIMIT = 5_000
# Words on a picture message: more would be too small to read.
PICTURE_TEXT_LIMIT = 400
MAX_MEMBERS = 500
PAUSE_BETWEEN_MEMBERS = 0.5
KINDS = ("message", "verse", "picture")
# The member code in the stop links of the copy kept of a sent email (group_message_copies): each member's links
# carry their own, so the copy shows this instead. It matches no member, so the links stop nothing.
STOP_CODE_PLACEHOLDER = "MEMBER-STOP-CODE"


class GroupProblem(Exception):
  """A group cannot be saved or a message sent; the text says why and is fit to show the leader."""


def _one_line(value: str, label: str, limit: int, required: bool = True) -> str:
  value = " ".join((value or "").split())
  if required and not value:
    raise GroupProblem(f"The {label} is needed.")
  if CONTROL_CHARACTERS.search(value):
    raise GroupProblem(f"The {label} must be plain text on one line.")
  return value[:limit]


def _text(value: str, label: str, limit: int) -> str:
  value = (value or "").replace("\r\n", "\n").strip()
  if not value:
    raise GroupProblem(f"The {label} is needed.")
  if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", value):
    raise GroupProblem(f"The {label} has characters that cannot be sent.")
  if len(value) > limit:
    raise GroupProblem(f"The {label} can be at most {limit:,} characters.")
  return value


# --- groups ------------------------------------------------------------------------------------------------


def shown_name(table: str = "g") -> str:
  """SQL for a group's or team's name as the lists show it: a team imported from Planning Center has its service
  type after it, "Communion (Sunday Service)" (migration 138; the owner's request, 2026-12-18, as Planning Center
  has teams of one name in different service types). The name itself is unchanged (Change the team edits it)."""
  return (
    f"({table}.name || CASE WHEN {table}.planning_center_service_type <> '' "
    f"THEN ' (' || {table}.planning_center_service_type || ')' ELSE '' END)"
  )


def _describe_group(row) -> dict:
  return {
    "id": row[0], "name": row[1], "description": row[2], "owner_uid": row[3], "owner_name": row[4],
    # The leader's address is kept encrypted (pii.py).
    "owner_email": pii.decrypt(row[5]), "created_at": row[6].isoformat(), "member_count": row[7], "last_sent_at": row[8].isoformat() if row[8] else None,
    # Its Description (migration 076): one line, the title of its sign-up sheet ('' for none).
    "headline": row[9],
    # The Planning Center group it was imported from (planning_center_groups.py; migration 130), or None.
    "planning_center_group_id": row[10],
    # The Planning Center group a site group is linked to (migration 133), with the name of the group imported
    # from it ('' when that group is not on the site now), or None.
    "linked_planning_center_group_id": row[11],
    "linked_planning_center_group_name": row[12] or "",
    # 'group' or 'team' (migration 135; the owner's request, 2026-12-18: teams "almost identical to groups ... but
    # the planning center side will be teams"). A team is a group in every other way.
    "kind": row[13],
    # The Planning Center Services team a team was imported from, or None (planning_center_teams.py).
    "planning_center_team_id": row[14],
    # The Planning Center team a team made on the site is linked to, with the name of the team imported from it.
    "linked_planning_center_team_id": row[15],
    "linked_planning_center_team_name": row[16] or "",
    # Its name with its Planning Center service type after it, as the lists show it (shown_name), and that
    # service type alone ('' for none).
    "shown_name": row[17],
    "planning_center_service_type": row[18],
    # A team whose members may view the Planning Center songs on the site (team_songs.py; migration 142). Set on
    # Change the team, never synced with Planning Center.
    "can_view_songs": row[19],
    # Whether its leader is emailed 3 days before each member's birthday (birthday_reminders.py; migration 162).
    "birthday_reminders": row[20],
    # "Hide from tasks" (migration 167; teams only): the team and its tasks are left out of the task lists.
    "hide_from_tasks": row[21],
  }


GROUP_COLUMNS = """
  g.id, g.name, g.description, g.owner_uid, g.owner_name, g.owner_email, g.created_at,
  (SELECT count(*) FROM group_members m LEFT JOIN users u ON u.id = m.user_id WHERE m.group_id = g.id AND u.disabled_at IS NULL),
  (SELECT max(sent_at) FROM group_messages s WHERE s.group_id = g.id),
  g.headline, g.planning_center_group_id, g.linked_planning_center_group_id,
  (SELECT p.name FROM member_groups p WHERE p.planning_center_group_id = g.linked_planning_center_group_id),
  g.kind, g.planning_center_team_id, g.linked_planning_center_team_id,
  (SELECT {linked} FROM member_groups p WHERE p.planning_center_team_id = g.linked_planning_center_team_id),
  {shown}, g.planning_center_service_type, g.can_view_songs, g.birthday_reminders,
  g.hide_from_tasks
"""

GROUP_COLUMNS = GROUP_COLUMNS.format(linked=shown_name("p"), shown=shown_name("g"))

GROUP_KINDS = ("group", "team")


def list_groups(owner_uid: int | None = None, kind: str | None = None) -> list[dict]:
  """The groups by name: one leader's (owner_uid), or all; only groups or only teams (kind), or both."""
  with connect() as connection:
    rows = connection.execute(
      f"""SELECT {GROUP_COLUMNS} FROM member_groups g
      WHERE (%(owner)s::int IS NULL OR g.owner_uid = %(owner)s) AND (%(kind)s::text IS NULL OR g.kind = %(kind)s)
      ORDER BY lower(g.name), g.id""",
      {"owner": owner_uid, "kind": kind},
    ).fetchall()
  # The lists show each team with its Planning Center service type (shown_name).
  return [{**group, "name": group["shown_name"]} for group in (_describe_group(row) for row in rows)]


def get_group(group_id: int) -> dict:
  with connect() as connection:
    row = connection.execute(f"SELECT {GROUP_COLUMNS} FROM member_groups g WHERE g.id = %s", (group_id,)).fetchone()
  if row is None:
    raise GroupProblem("That group does not exist (it may have been deleted).")
  group = _describe_group(row)
  group["members"] = list_members(group_id)
  group["positions"] = list_positions(group_id) if group["kind"] == "team" else []
  return group


def save_group(
  group_id: int | None, details: dict, owner_uid: int, owner_name: str, owner_email: str, set_owner: bool = False
) -> dict:
  """Makes a group (group_id None) or changes its name and description. The owner is set when it is made, and
  their name and address (the Reply-To of its emails) are brought up to date on every change. With set_owner
  (an administrator choosing another leader; Drupal checks who may) the group moves to the owner given."""
  name = _one_line(details.get("name", ""), "group's name", NAME_LIMIT)
  if details.get("description_html") is not None:
    # The leader's notes written in the editor (2026-11-17): cleaned like a message (only the allowed tags), or ""
    # when there is nothing in them. The group page shows them formatted.
    raw = str(details["description_html"])
    try:
      description = check_rich_text(raw, DESCRIPTION_LIMIT * 10, DESCRIPTION_LIMIT, "notes", FormattedCleaner)["html"]
    except ContactProblem as problem:
      if "write something" not in str(problem):
        raise GroupProblem(str(problem)) from problem
      description = ""
  else:
    description = (details.get("description") or "").strip()[:DESCRIPTION_LIMIT]
  # The Description (one line; the sign-up sheet's title). Left out of a change, it stays.
  headline = None
  if details.get("headline") is not None:
    headline = " ".join(str(details["headline"]).split())
    if len(headline) > HEADLINE_LIMIT:
      raise GroupProblem(f"The description can be up to {HEADLINE_LIMIT} characters.")
  kind = str(details.get("kind") or "group")
  if kind not in GROUP_KINDS:
    raise GroupProblem("A group or a team?")
  # Can View Songs (teams only; 2026-12-20). None (left out) keeps it.
  can_view_songs = details.get("can_view_songs")
  if can_view_songs is not None:
    can_view_songs = can_view_songs is True or str(can_view_songs).lower() in ("1", "true", "yes")
  # Hide from tasks (teams only; 2026-12-25). None (left out) keeps it.
  hide_from_tasks = details.get("hide_from_tasks")
  if hide_from_tasks is not None:
    hide_from_tasks = hide_from_tasks is True or str(hide_from_tasks).lower() in ("1", "true", "yes")
  # Birthday Reminders (2026-12-22), with its leader's time zone. None (left out) keeps each.
  birthday_reminders = details.get("birthday_reminders")
  if birthday_reminders is not None:
    birthday_reminders = birthday_reminders is True or str(birthday_reminders).lower() in ("1", "true", "yes")
  leader_timezone = details.get("leader_timezone") or None
  if leader_timezone is not None and not is_timezone(str(leader_timezone)):
    raise GroupProblem("That is not a time zone.")
  with connect() as connection:
    if group_id is not None:
      found = connection.execute("SELECT kind FROM member_groups WHERE id = %s", (group_id,)).fetchone()
      if found is None:
        raise GroupProblem("That group does not exist (it may have been deleted).")
      kind = found[0]
    team_link = _team_link(connection, group_id, kind, details.get("linked_planning_center_team_id"))
    if kind == "team" and details.get("linked_planning_center_group_id") is not None:
      raise GroupProblem("A team is linked to a Planning Center team, not a group.")
    # The Planning Center group to link it to (migration 133): None keeps the link, "" takes it off, else the
    # Planning Center id of a group imported from it. A group imported from Planning Center is never linked.
    link = details.get("linked_planning_center_group_id")
    if link is not None:
      link = str(link).strip() or None
      if link is not None:
        if group_id is not None and connection.execute(
          "SELECT 1 FROM member_groups WHERE id = %s AND planning_center_group_id IS NOT NULL", (group_id,)
        ).fetchone():
          raise GroupProblem("A group imported from Planning Center cannot be linked to another one.")
        # The link it has already is kept, even before that group's copy is imported.
        keeps = group_id is not None and connection.execute(
          "SELECT 1 FROM member_groups WHERE id = %s AND linked_planning_center_group_id = %s", (group_id, link),
        ).fetchone()
        if not keeps and not connection.execute("SELECT 1 FROM member_groups WHERE planning_center_group_id = %s", (link,)).fetchone():
          raise GroupProblem("That Planning Center group is not on the site (import the groups from Planning Center first).")
    if group_id is None:
      group_id = connection.execute(
        """INSERT INTO member_groups (name, description, headline, owner_uid, owner_name, owner_email, owner_email_lookup,
             linked_planning_center_group_id, kind, linked_planning_center_team_id)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
        (name, description, headline or "", owner_uid, owner_name, pii.encrypt(owner_email), pii.email_lookup(owner_email),
         link, kind, team_link or None),
      ).fetchone()[0]
    else:
      changed = connection.execute(
        """
        UPDATE member_groups SET name = %s, description = %s, headline = COALESCE(%s, headline),
          owner_name = CASE WHEN owner_uid = %s THEN %s ELSE owner_name END,
          owner_email = CASE WHEN owner_uid = %s THEN %s ELSE owner_email END,
          owner_email_lookup = CASE WHEN owner_uid = %s THEN %s ELSE owner_email_lookup END
        WHERE id = %s RETURNING id
        """,
        (name, description, headline, owner_uid, owner_name, owner_uid, pii.encrypt(owner_email), owner_uid,
         pii.email_lookup(owner_email), group_id),
      ).fetchone()
      if changed is None:
        raise GroupProblem("That group does not exist (it may have been deleted).")
      if "linked_planning_center_group_id" in details and details["linked_planning_center_group_id"] is not None:
        connection.execute("UPDATE member_groups SET linked_planning_center_group_id = %s WHERE id = %s", (link, group_id))
      if team_link is not None:
        connection.execute("UPDATE member_groups SET linked_planning_center_team_id = %s WHERE id = %s", (team_link or None, group_id))
      if set_owner:
        connection.execute(
          "UPDATE member_groups SET owner_uid = %s, owner_name = %s, owner_email = %s, owner_email_lookup = %s WHERE id = %s",
          (owner_uid, owner_name, pii.encrypt(owner_email), pii.email_lookup(owner_email), group_id),
        )
    if can_view_songs is not None:
      if can_view_songs and kind != "team":
        raise GroupProblem("Only a team can let its members view the songs.")
      connection.execute("UPDATE member_groups SET can_view_songs = %s WHERE id = %s", (can_view_songs, group_id))
    if hide_from_tasks is not None:
      if hide_from_tasks and kind != "team":
        raise GroupProblem("Only a team can be hidden from tasks.")
      connection.execute("UPDATE member_groups SET hide_from_tasks = %s WHERE id = %s", (hide_from_tasks, group_id))
    connection.execute(
      """UPDATE member_groups SET birthday_reminders = COALESCE(%s, birthday_reminders),
           birthday_reminders_timezone = COALESCE(%s, birthday_reminders_timezone) WHERE id = %s""",
      (birthday_reminders, leader_timezone, group_id),
    )
  return get_group(group_id)


def planning_center_link_choices(kind: str = "group") -> dict:
  """For the group (or team) form's Planning Center drop-down: whether Planning Center is set up, and the groups
  (or teams) imported from it (their Planning Center id and name, by name). The drop-down is offered only when both
  are there."""
  import planning_center

  column = "planning_center_team_id" if kind == "team" else "planning_center_group_id"
  with connect() as connection:
    rows = connection.execute(
      f"SELECT {column}, {shown_name('member_groups')} FROM member_groups WHERE {column} IS NOT NULL ORDER BY lower(name), id"
    ).fetchall()
  return {"set_up": planning_center.is_configured(), "groups": [{"id": row[0], "name": row[1]} for row in rows]}


def _team_link(connection, group_id: int | None, kind: str, value) -> str | None:
  """The Planning Center team a team made on the site is to be linked to: None keeps the link, "" takes it off,
  else the Planning Center id of a team imported from it (never by name: the owner's rule). Only for teams."""
  if value is None:
    return None
  link = str(value).strip()
  if kind != "team":
    if link:
      raise GroupProblem("A group is linked to a Planning Center group, not a team.")
    return None
  if not link:
    return ""
  if group_id is not None and connection.execute(
    "SELECT 1 FROM member_groups WHERE id = %s AND planning_center_team_id IS NOT NULL", (group_id,)
  ).fetchone():
    raise GroupProblem("A team imported from Planning Center cannot be linked to another one.")
  keeps = group_id is not None and connection.execute(
    "SELECT 1 FROM member_groups WHERE id = %s AND linked_planning_center_team_id = %s", (group_id, link),
  ).fetchone()
  if not keeps and not connection.execute("SELECT 1 FROM member_groups WHERE planning_center_team_id = %s", (link,)).fetchone():
    raise GroupProblem("That Planning Center team is not on the site (import the teams from Planning Center first).")
  return link


def delete_group(group_id: int) -> dict:
  """Deletes a group with its members (not their site accounts) and its record of messages."""
  group = get_group(group_id)
  with connect() as connection:
    connection.execute("DELETE FROM member_groups WHERE id = %s", (group_id,))
  return group


# --- members -----------------------------------------------------------------------------------------------

MEMBER_COLUMNS = """
  m.id, m.user_id, m.stopped_at,
  CASE WHEN m.user_id IS NULL THEN m.name
       ELSE COALESCE(NULLIF(trim(concat_ws(' ', u.first_name, u.last_name)), ''), m.name, '') END,
  COALESCE(u.email, m.email), CASE WHEN m.user_id IS NULL THEN m.phone ELSE u.phone END,
  (u.email_verified_at IS NOT NULL OR u.phone_verified_at IS NOT NULL), m.schedules_stopped_at IS NOT NULL,
  (SELECT count(*) FROM group_schedule_stops s WHERE s.member_id = m.id), u.disabled_at IS NOT NULL,
  m.planning_center_leader
"""


def _how(connection, user_id: int | None, verified: bool, stopped: bool, closed: bool = False) -> str:
  """How the group's messages reach a member, in words for the leader."""
  if closed:
    return "Nothing: they closed their account"
  if stopped:
    return "Stopped (they followed the stop link in an email)"
  if user_id is None:
    return "Email"
  if not verified:
    return "Nothing until they confirm their email address or phone number"
  by_email, number = sms.delivery_for_user(connection, user_id)
  return "Email and text" if by_email and number else ("Text" if number else "Email")


def list_members(group_id: int) -> list[dict]:
  with connect() as connection:
    rows = connection.execute(
      f"""
      SELECT {MEMBER_COLUMNS} FROM group_members m LEFT JOIN users u ON u.id = m.user_id
      WHERE m.group_id = %s AND u.disabled_at IS NULL ORDER BY m.id
      """,
      (group_id,),
    ).fetchall()
    # Addresses and phones are encrypted (pii.py): decrypted here, then sorted by name (else address).
    rows = [(*row[:4], pii.decrypt(row[4]), pii.decrypt(row[5]) or "", *row[6:]) for row in rows]
    rows.sort(key=lambda row: (row[3] or row[4] or "").lower())
    # A team member's positions on it (team_member_positions; nothing for a group's members).
    positions: dict[int, list[dict]] = {}
    for member_id, position_id, position_name, from_planning_center in connection.execute(
      """SELECT tm.member_id, p.id, p.name, tm.from_planning_center FROM team_member_positions tm
      JOIN team_positions p ON p.id = tm.position_id JOIN group_members m ON m.id = tm.member_id
      WHERE m.group_id = %s ORDER BY p.sequence, lower(p.name), p.id""",
      (group_id,),
    ).fetchall():
      positions.setdefault(member_id, []).append({"id": position_id, "name": position_name, "from_planning_center": from_planning_center})
    return [
      {
        "id": row[0], "is_account": row[1] is not None, "user_id": row[1], "stopped": row[2] is not None,
        "confirmed": row[1] is None or (bool(row[6]) and not row[9]), "closed": bool(row[9]),
        "name": row[3], "email": row[4] or "", "phone": row[5],
        "receives": _how(connection, row[1], row[6], row[2] is not None, bool(row[9])),
        # Scheduled emails they stopped: all of them, or how many (stop_schedule_with_token).
        "schedules_stopped": bool(row[7]), "stopped_schedules": row[8],
        # A leader of the team in Planning Center (planning_center_teams.py), shown beside the name.
        "planning_center_leader": bool(row[10]),
        "positions": positions.get(row[0], []),
      }
      for row in rows
    ]


def _member_details(details: dict) -> tuple[str, str, str]:
  try:
    email = normalize_email(details.get("email", ""))
  except AccountProblem as problem:
    raise GroupProblem(str(problem)) from problem
  name = _one_line(details.get("name", ""), "name", NAME_LIMIT, required=False)
  phone = sms.format_phone(_one_line(details.get("phone", ""), "phone number", 40, required=False))
  return email, name, phone


def add_member(group_id: int, details: dict) -> dict:
  """Adds a member by email address: the site account with that address, else a contact with the name given."""
  get_group(group_id)
  email, name, phone = _member_details(details)
  with connect() as connection:
    if connection.execute("SELECT count(*) FROM group_members WHERE group_id = %s", (group_id,)).fetchone()[0] >= MAX_MEMBERS:
      raise GroupProblem(f"A group can have at most {MAX_MEMBERS} members.")
    lookup = pii.email_lookup(email)
    # When people share the address (users.shares_login), it is the account that logs in with it.
    account = connection.execute(
      """SELECT id, disabled_at IS NOT NULL FROM users WHERE email_lookup = %s
      ORDER BY disabled_at IS NOT NULL, shares_login, id LIMIT 1""",
      (lookup,),
    ).fetchone()
    if account and account[1]:
      raise GroupProblem("That address belongs to a closed account, so it cannot be added.")
    taken = connection.execute(
      "SELECT 1 FROM group_members WHERE group_id = %s AND (user_id = %s OR email_lookup = %s)",
      (group_id, account[0] if account else None, lookup),
    ).fetchone()
    if taken:
      raise GroupProblem("That person is already in the group.")
    if account is None and not name:
      raise GroupProblem("That address has no account on the site, so type the person's name too.")
    member_id = connection.execute(
      """
      INSERT INTO group_members (group_id, user_id, name, email, email_lookup, phone, stop_token)
      VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id
      """,
      (group_id, account[0] if account else None, name, None if account else pii.encrypt(email),
       None if account else lookup, pii.encrypt("" if account else phone), secrets.token_urlsafe(24)),
    ).fetchone()[0]
    if account:
      connection.execute("DELETE FROM group_member_removals WHERE group_id = %s AND user_id = %s", (group_id, account[0]))
    _give_positions(connection, group_id, member_id, account[0] if account else None, details.get("position_ids"))
  return next(member for member in list_members(group_id) if member["id"] == member_id)


def list_candidates(group_id: int) -> list[dict]:
  """The site's accounts that are not in the group yet, by name (the Add a member list; the owner's request,
  2026-11-16: "an easy way of adding site users from a multi-select list")."""
  get_group(group_id)
  with connect() as connection:
    rows = connection.execute(
      """
      SELECT u.id, COALESCE(NULLIF(trim(concat_ws(' ', u.first_name, u.last_name)), ''), ''), COALESCE(u.email, u.phone),
             (u.email_verified_at IS NOT NULL OR u.phone_verified_at IS NOT NULL)
      FROM users u
      WHERE u.disabled_at IS NULL AND NOT EXISTS (SELECT 1 FROM group_members m WHERE m.group_id = %s AND m.user_id = u.id)
      ORDER BY u.id
      """,
      (group_id,),
    ).fetchall()
  # Decrypted (pii.py), then by name, else address or phone.
  people = [{"id": row[0], "name": row[1], "email": pii.decrypt(row[2]) or "", "confirmed": row[3]} for row in rows]
  return sorted(people, key=lambda person: (person["name"] or person["email"]).lower())


def add_accounts(group_id: int, user_ids: list, position_ids: list | None = None) -> list[dict]:
  """Adds site accounts by their ids (ticked in the list). One already in the group, or no longer on the site,
  is passed over. On a team, each gets the positions chosen (position_ids). Returns the members added."""
  get_group(group_id)
  try:
    wanted = sorted({int(user_id) for user_id in user_ids})
  except (TypeError, ValueError):
    raise GroupProblem("Please tick the people to add.")
  if not wanted:
    raise GroupProblem("Please tick the people to add.")
  added = []
  with connect() as connection:
    present = connection.execute("SELECT count(*) FROM group_members WHERE group_id = %s", (group_id,)).fetchone()[0]
    if present + len(wanted) > MAX_MEMBERS:
      raise GroupProblem(f"A group can have at most {MAX_MEMBERS} members.")
    for user_id in wanted:
      row = connection.execute(
        """
        INSERT INTO group_members (group_id, user_id, stop_token)
        SELECT %s, id, %s FROM users WHERE id = %s
          AND NOT EXISTS (SELECT 1 FROM group_members WHERE group_id = %s AND user_id = %s)
        RETURNING id
        """,
        (group_id, secrets.token_urlsafe(24), user_id, group_id, user_id),
      ).fetchone()
      if row:
        added.append(row[0])
        connection.execute("DELETE FROM group_member_removals WHERE group_id = %s AND user_id = %s", (group_id, user_id))
        _give_positions(connection, group_id, row[0], user_id, position_ids)
  return [member for member in list_members(group_id) if member["id"] in added]


def membership_choices() -> list[str]:
  """The Planning Center memberships the site's accounts have ("Member", "Attender" ...), A to Z: the choices of a
  group's Import page. The membership is kept encrypted (pii.py), so it is read and decrypted here."""
  with connect() as connection:
    rows = connection.execute(
      "SELECT planning_center_membership FROM users WHERE planning_center_membership IS NOT NULL"
    ).fetchall()
  found: dict[str, str] = {}
  for (stored,) in rows:
    text = " ".join((pii.decrypt(stored) or "").split())
    if text:
      found.setdefault(text.casefold(), text)
  return sorted(found.values(), key=str.casefold)


def import_members(group_id: int, details: dict) -> dict:
  """A group's Import page (the owner's request, 2026-12-16; it will choose people other ways later, so it is called
  Import): adds to the group every open site account whose Planning Center membership is one of
  details["memberships"] (any case).
  Someone already in the group is skipped; nobody is ever taken out (the owner's rule, 2026-12-16). Returns the
  members added, how many were in the group already, and how many accounts have those memberships."""
  get_group(group_id)
  memberships = details.get("memberships") or []
  if not isinstance(memberships, list):
    raise GroupProblem("Please choose at least one membership.")
  wanted = {" ".join(str(each).split()).casefold() for each in memberships if str(each).strip()}
  if not wanted:
    raise GroupProblem("Please choose at least one membership.")
  with connect() as connection:
    rows = connection.execute(
      """
      SELECT u.id, u.planning_center_membership,
             EXISTS (SELECT 1 FROM group_members m WHERE m.group_id = %s AND m.user_id = u.id)
      FROM users u
      WHERE u.disabled_at IS NULL AND u.planning_center_membership IS NOT NULL
      ORDER BY u.id
      """,
      (group_id,),
    ).fetchall()
    # The membership is encrypted (pii.py), so it is matched here after decrypting.
    matching = [(row[0], row[2]) for row in rows if " ".join((pii.decrypt(row[1]) or "").split()).casefold() in wanted]
    new_ids = [user_id for user_id, present in matching if not present]
    already = len(matching) - len(new_ids)
    present = connection.execute("SELECT count(*) FROM group_members WHERE group_id = %s", (group_id,)).fetchone()[0]
    if present + len(new_ids) > MAX_MEMBERS:
      raise GroupProblem(
        f"That would add {len(new_ids)} people, and a group can have at most {MAX_MEMBERS} members "
        f"({present} now). Nobody was added."
      )
    added = []
    for user_id in new_ids:
      row = connection.execute(
        """
        INSERT INTO group_members (group_id, user_id, stop_token)
        SELECT %s, %s, %s
        WHERE NOT EXISTS (SELECT 1 FROM group_members WHERE group_id = %s AND user_id = %s)
        RETURNING id
        """,
        (group_id, user_id, secrets.token_urlsafe(24), group_id, user_id),
      ).fetchone()
      if row:
        added.append(row[0])
  members = [member for member in list_members(group_id) if member["id"] in added]
  return {"added": members, "already": already + (len(new_ids) - len(added)), "matching": len(matching)}


def claim_contacts(connection, user_id: int) -> list[str]:
  """Turns the contacts with this account's email address into the account itself, in every group, once the
  address is confirmed (added 2026-12-03 at the owner's request: an administrator puts someone in a group as a
  contact before they sign up, and signing up and confirming the address does the rest; members never choose a
  group). The contact keeps its place, its stop choices and its stop links; from then on the account's own name,
  address and way of getting messages are used. A contact in a group the account is in already is removed. Run
  wherever an address becomes confirmed (accounts.verify_email, reset_password, Site users). Returns the names of
  the groups joined."""
  account = connection.execute(
    "SELECT email_lookup FROM users WHERE id = %s AND email_verified_at IS NOT NULL AND email_lookup IS NOT NULL AND NOT shares_login",
    (user_id,),
  ).fetchone()
  if account is None:
    return []
  contacts = connection.execute(
    """
    SELECT m.id, m.group_id, g.name FROM group_members m JOIN member_groups g ON g.id = m.group_id
    WHERE m.user_id IS NULL AND m.email_lookup = %s ORDER BY lower(g.name)
    """,
    (account[0],),
  ).fetchall()
  joined = []
  for member_id, group_id, group_name in contacts:
    already = connection.execute(
      "SELECT 1 FROM group_members WHERE group_id = %s AND user_id = %s", (group_id, user_id)
    ).fetchone()
    if already:
      connection.execute("DELETE FROM group_members WHERE id = %s", (member_id,))
      continue
    connection.execute(
      "UPDATE group_members SET user_id = %s, email = NULL, email_lookup = NULL, phone = %s WHERE id = %s",
      (user_id, pii.encrypt(""), member_id),
    )
    joined.append(group_name)
    logger.info("Account %s took the place of its contact in group %s.", user_id, group_id)
  return joined


def account_groups(user_id: int) -> dict:
  """For the email about a new account (new_account_emails): {"in": the groups it is in, "waiting": the groups
  where a contact has its address but it is not confirmed yet}, names only."""
  with connect() as connection:
    member_of = connection.execute(
      """SELECT g.name FROM group_members m JOIN member_groups g ON g.id = m.group_id
      WHERE m.user_id = %s ORDER BY lower(g.name)""",
      (user_id,),
    ).fetchall()
    waiting = connection.execute(
      """SELECT g.name FROM users u JOIN group_members m ON m.email_lookup = u.email_lookup AND m.user_id IS NULL
      JOIN member_groups g ON g.id = m.group_id WHERE u.id = %s AND u.email_lookup IS NOT NULL AND NOT u.shares_login ORDER BY lower(g.name)""",
      (user_id,),
    ).fetchall()
  return {"in": [row[0] for row in member_of], "waiting": [row[0] for row in waiting]}


def user_group_ids(user_id: int) -> list[int]:
  """The groups an account is in (the Add to groups page)."""
  with connect() as connection:
    rows = connection.execute("SELECT group_id FROM group_members WHERE user_id = %s", (user_id,)).fetchall()
  return sorted(row[0] for row in rows)


def update_member(group_id: int, member_id: int, details: dict) -> dict:
  """Changes a contact's name, address and phone. An account member's details are their own (My account)."""
  with connect() as connection:
    row = connection.execute("SELECT user_id FROM group_members WHERE id = %s AND group_id = %s", (member_id, group_id)).fetchone()
  if row is None:
    raise GroupProblem("That member is not in the group (they may have been removed).")
  if row[0] is not None:
    raise GroupProblem("This member has an account on the site; they change their own details on My account.")
  email, name, phone = _member_details(details)
  if not name:
    raise GroupProblem("The name is needed.")
  with connect() as connection:
    lookup = pii.email_lookup(email)
    if connection.execute(
      "SELECT 1 FROM group_members WHERE group_id = %s AND email_lookup = %s AND id <> %s", (group_id, lookup, member_id)
    ).fetchone():
      raise GroupProblem("Another member of the group has that address.")
    connection.execute(
      "UPDATE group_members SET name = %s, email = %s, email_lookup = %s, phone = %s WHERE id = %s",
      (name, pii.encrypt(email), lookup, pii.encrypt(phone), member_id),
    )
  return next(member for member in list_members(group_id) if member["id"] == member_id)


def remove_member(group_id: int, member_id: int) -> dict:
  found = [member for member in list_members(group_id) if member["id"] == member_id]
  if not found:
    raise GroupProblem("That member is not in the group (they may have been removed).")
  with connect() as connection:
    user_id = connection.execute(
      "DELETE FROM group_members WHERE id = %s AND group_id = %s RETURNING user_id", (member_id, group_id),
    ).fetchone()
    # Remembered, so the Planning Center import and Sync Group never put them back (migration 134; the owner,
    # 2026-12-18: "I might want to change members on FSB without changing planning center").
    if user_id and user_id[0] is not None:
      connection.execute(
        "INSERT INTO group_member_removals (group_id, user_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
        (group_id, user_id[0]),
      )
  return found[0]


def restart_schedules(group_id: int, member_id: int) -> dict:
  """Undoes a member's stopped scheduled emails (the group page's "Start scheduled emails again"; added 2026-11-17 at
  the owner's request): both the ones they stopped one by one and "all scheduled emails from this group". It does
  not undo the group's own stop link (stopped_at: everything from the group). Returns the member."""
  with connect() as connection:
    found = connection.execute("SELECT 1 FROM group_members WHERE id = %s AND group_id = %s", (member_id, group_id)).fetchone()
    if found is None:
      raise GroupProblem("That member is not in the group (they may have been removed).")
    connection.execute("DELETE FROM group_schedule_stops WHERE member_id = %s", (member_id,))
    connection.execute("UPDATE group_members SET schedules_stopped_at = NULL WHERE id = %s", (member_id,))
  return next(member for member in list_members(group_id) if member["id"] == member_id)


# --- team positions (migration 135) ----------------------------------------------------------------------------

POSITION_NAME_LIMIT = 120
MAX_POSITIONS = 200


def _team(connection, group_id: int) -> None:
  row = connection.execute("SELECT kind FROM member_groups WHERE id = %s", (group_id,)).fetchone()
  if row is None:
    raise GroupProblem("That team does not exist (it may have been deleted).")
  if row[0] != "team":
    raise GroupProblem("Only teams have positions.")


def list_positions(group_id: int) -> list[dict]:
  """A team's positions in Planning Center's order, then by name: {id, name, from_planning_center (read only on the
  site), member_count}."""
  with connect() as connection:
    rows = connection.execute(
      """SELECT p.id, p.name, p.planning_center_position_id IS NOT NULL,
        (SELECT count(*) FROM team_member_positions tm WHERE tm.position_id = p.id)
      FROM team_positions p WHERE p.group_id = %s ORDER BY p.sequence, lower(p.name), p.id""",
      (group_id,),
    ).fetchall()
  return [{"id": row[0], "name": row[1], "from_planning_center": row[2], "member_count": row[3]} for row in rows]


def save_position(group_id: int, position_id: int | None, name: str) -> dict:
  """Adds a position to a team (position_id None) or renames one of the site's own. Positions that come from
  Planning Center keep Planning Center's name (the import keeps them in step)."""
  name = _one_line(name, "position's name", POSITION_NAME_LIMIT)
  with connect() as connection:
    _team(connection, group_id)
    if connection.execute(
      "SELECT 1 FROM team_positions WHERE group_id = %s AND lower(name) = lower(%s) AND id IS DISTINCT FROM %s",
      (group_id, name, position_id),
    ).fetchone():
      raise GroupProblem("The team has a position with that name already.")
    if position_id is None:
      if connection.execute("SELECT count(*) FROM team_positions WHERE group_id = %s", (group_id,)).fetchone()[0] >= MAX_POSITIONS:
        raise GroupProblem(f"A team can have at most {MAX_POSITIONS} positions.")
      sequence = connection.execute(
        "SELECT COALESCE(max(sequence), 0) + 1 FROM team_positions WHERE group_id = %s", (group_id,),
      ).fetchone()[0]
      position_id = connection.execute(
        "INSERT INTO team_positions (group_id, name, sequence) VALUES (%s, %s, %s) RETURNING id", (group_id, name, sequence),
      ).fetchone()[0]
    else:
      row = connection.execute(
        "SELECT planning_center_position_id FROM team_positions WHERE id = %s AND group_id = %s", (position_id, group_id),
      ).fetchone()
      if row is None:
        raise GroupProblem("That position is not on the team (it may have been deleted).")
      if row[0] is not None:
        raise GroupProblem("This position comes from Planning Center; change it there.")
      connection.execute("UPDATE team_positions SET name = %s WHERE id = %s", (name, position_id))
  return next(each for each in list_positions(group_id) if each["id"] == position_id)


def delete_position(group_id: int, position_id: int) -> dict:
  """Deletes one of the site's own positions from a team (and from the members who had it)."""
  found = next((each for each in list_positions(group_id) if each["id"] == position_id), None)
  if found is None:
    raise GroupProblem("That position is not on the team (it may have been deleted).")
  if found["from_planning_center"]:
    raise GroupProblem("This position comes from Planning Center; it stays while Planning Center has it.")
  with connect() as connection:
    connection.execute("DELETE FROM team_positions WHERE id = %s AND group_id = %s", (position_id, group_id))
  return found


def _wanted_positions(connection, group_id: int, position_ids) -> set[int]:
  if position_ids is None:
    return set()
  try:
    wanted = {int(each) for each in position_ids}
  except (TypeError, ValueError):
    raise GroupProblem("Those positions could not be read.")
  if not wanted:
    return set()
  _team(connection, group_id)
  known = {row[0] for row in connection.execute("SELECT id FROM team_positions WHERE group_id = %s", (group_id,)).fetchall()}
  if wanted - known:
    raise GroupProblem("That position is not on the team (it may have been deleted).")
  return wanted


def _give_positions(connection, group_id: int, member_id: int, user_id: int | None, position_ids) -> None:
  """Gives a member just added the positions chosen on Add a member."""
  for position_id in sorted(_wanted_positions(connection, group_id, position_ids)):
    connection.execute(
      "INSERT INTO team_member_positions (member_id, position_id) VALUES (%s, %s) ON CONFLICT DO NOTHING", (member_id, position_id),
    )
    if user_id is not None:
      connection.execute("DELETE FROM team_position_removals WHERE position_id = %s AND user_id = %s", (position_id, user_id))


def set_member_positions(group_id: int, member_id: int, position_ids: list) -> dict:
  """A member's positions on a team are now exactly those given (the multi-select). A position taken off a site
  account is remembered (team_position_removals), so the Planning Center import and Sync Team never put it back;
  one given again clears that. Nothing is changed in Planning Center. Returns the member."""
  with connect() as connection:
    _team(connection, group_id)
    row = connection.execute("SELECT user_id FROM group_members WHERE id = %s AND group_id = %s", (member_id, group_id)).fetchone()
    if row is None:
      raise GroupProblem("That member is not on the team (they may have been removed).")
    user_id = row[0]
    wanted = _wanted_positions(connection, group_id, position_ids)
    held = {each[0] for each in connection.execute("SELECT position_id FROM team_member_positions WHERE member_id = %s", (member_id,)).fetchall()}
    for position_id in sorted(held - wanted):
      connection.execute("DELETE FROM team_member_positions WHERE member_id = %s AND position_id = %s", (member_id, position_id))
      if user_id is not None:
        connection.execute(
          "INSERT INTO team_position_removals (position_id, user_id) VALUES (%s, %s) ON CONFLICT DO NOTHING", (position_id, user_id),
        )
    for position_id in sorted(wanted - held):
      connection.execute("INSERT INTO team_member_positions (member_id, position_id) VALUES (%s, %s)", (member_id, position_id))
      if user_id is not None:
        connection.execute("DELETE FROM team_position_removals WHERE position_id = %s AND user_id = %s", (position_id, user_id))
  return next(member for member in list_members(group_id) if member["id"] == member_id)


def give_every_position(group_id: int) -> dict:
  """Assign positions to all members (the owner's request, 2026-12-18): every member of the team is given every
  one of its positions, those from Planning Center and the site's own. Only adds; a position given again clears its
  removal, as when ticked by hand. Nothing is changed in Planning Center (Sync Team does that, adding only).
  Returns {members, positions, added}."""
  with connect() as connection:
    _team(connection, group_id)
    positions = [each[0] for each in connection.execute("SELECT id FROM team_positions WHERE group_id = %s", (group_id,)).fetchall()]
    members = connection.execute("SELECT id, user_id FROM group_members WHERE group_id = %s", (group_id,)).fetchall()
    added = 0
    for member_id, user_id in members:
      for position_id in positions:
        inserted = connection.execute(
          "INSERT INTO team_member_positions (member_id, position_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
          (member_id, position_id),
        ).rowcount
        added += inserted
        if user_id is not None:
          connection.execute("DELETE FROM team_position_removals WHERE position_id = %s AND user_id = %s", (position_id, user_id))
  return {"members": len(members), "positions": len(positions), "added": added}


def stop_with_token(connection, token: str) -> str | None:
  """The stop link of a group email: that member gets no more messages from that group. Returns the group's
  name, or None when the token is not a group's."""
  row = connection.execute(
    """
    UPDATE group_members SET stopped_at = COALESCE(stopped_at, now()) WHERE stop_token = %s
    RETURNING (SELECT name FROM member_groups WHERE id = group_members.group_id)
    """,
    (token,),
  ).fetchone()
  return row[0] if row else None


def schedule_stop_token(token: str, schedule_id) -> str:
  """The token of a scheduled email's stop links: the member's stop_token (token_urlsafe, never a dot) with
  ".s<schedule id>" (this scheduled email) or ".sall" (all the group's scheduled emails). The site's stop page and
  the one-click endpoint pass it to subscriptions.unsubscribe_with_token like any other."""
  return f"{token}.s{schedule_id}"


def stop_schedule_with_token(connection, token: str) -> tuple[str, str] | None:
  """A scheduled email's stop link (schedule_stop_token): records that the member stopped that scheduled email
  (group_schedule_stops) or all the group's scheduled emails (group_members.schedules_stopped_at). The member stays
  in the group and still gets what the leader sends by hand. Returns what was stopped, in words, and the sentence
  the stop page shows (2026-11-17: "clearer wording"), or None when the token is not one of these."""
  match = re.fullmatch(r"([A-Za-z0-9_-]{8,64})\.s(all|\d{1,9})", token or "")
  if match is None:
    return None
  member = connection.execute(
    "SELECT m.id, m.group_id, g.name FROM group_members m JOIN member_groups g ON g.id = m.group_id WHERE m.stop_token = %s",
    (match[1],),
  ).fetchone()
  if member is None:
    return None
  member_id, group_id, group_name = member
  if match[2] == "all":
    connection.execute("UPDATE group_members SET schedules_stopped_at = COALESCE(schedules_stopped_at, now()) WHERE id = %s", (member_id,))
    return (
      f"the scheduled emails from the group “{group_name}” (you stay in the group)",
      f"You will not get any scheduled emails from the group “{group_name}” any more. You are still in the group, and "
      "still get the messages your leader sends.",
    )
  schedule = connection.execute(
    "SELECT kind, subject FROM group_schedules WHERE id = %s AND group_id = %s", (int(match[2]), group_id)
  ).fetchone()
  if schedule is None:
    return None
  connection.execute(
    "INSERT INTO group_schedule_stops (schedule_id, member_id) VALUES (%s, %s) ON CONFLICT DO NOTHING", (int(match[2]), member_id)
  )
  what = "verse card" if schedule[0] == "verse" else f"“{schedule[1]}”"
  sentence_what = "the scheduled verse card" if schedule[0] == "verse" else f"the scheduled email “{schedule[1]}”"
  return (
    f"the scheduled {what} from the group “{group_name}” (you stay in the group)",
    f"You will not get {sentence_what} from the group “{group_name}” any more. You are still in the group, and still "
    "get the messages your leader sends and its other scheduled emails.",
  )


# --- previews ----------------------------------------------------------------------------------------------


def preview_verse(chooser=random) -> dict:
  """A random well-known verse as a card, saved so the same card can be sent (send with its card and verse)."""
  with connect() as connection:
    verse = verse_a_day.pick_verse(connection, list(day_cards._pool()), chooser=chooser)
  if verse is None:
    raise GroupProblem("There is no Bible to choose a verse from.")
  caption = f"{verse['reference']} ({verse['translation']})"
  card = message_cards.make_card(verse["text"], caption, plain_if_none=True)
  if card is None:
    raise GroupProblem("The picture could not be made; try again.")
  return {
    "card": card.path.name, "image": message_cards.data_address(card), "words": verse["text"], "caption": caption,
    "verse": {key: verse[key] for key in ("translation", "book", "chapter", "verse")},
  }


def preview_picture(text: str) -> dict:
  """The leader's words over a random verse a day picture, saved so the same card can be sent."""
  text = _text(text, "words for the picture", PICTURE_TEXT_LIMIT)
  card = message_cards.make_card(text, "", plain_if_none=True)
  if card is None:
    raise GroupProblem("The picture could not be made; try again.")
  return {"card": card.path.name, "image": message_cards.data_address(card), "words": text}


# --- sending -----------------------------------------------------------------------------------------------


def compose_email(
  settings: dict, group: dict, token: str | None, subject: str, text: str, verse: dict | None, card, reached: int = 0,
  personal: bool = False, html: str | None = None, schedule: dict | None = None, to_address: str | None = None,
  signature: dict | None = None, show_sent_by: bool = True, card_attachment: bool = False, copy_for: str | None = None,
) -> EmailMessage:
  """One copy of a group email. show_sent_by: False leaves out the "Sent by … through …" line of the foot
  ("Add the “Sent by …” line", 2026-11-23); the member's stop links stay. Its To is the leader, never the member: send it with send_email(..., [member's
  address]). token is the member's stop link; None makes the leader's own copy (no stop link; it says how many
  it went to). personal: a message to that one member (email_member, sent at once or at its "Send at" time): only
  the leader's words, with **no foot** (no "Sent by ..." line, no stop link and no one-click header; the owner's
  request, 2026-11-18: "This is not a group email so we don't need it"); token is then not used, and its To is
  the member's own address (to_address; the same day: "make the to address the destination email and remove it from
  the bcc"), so it is sent to them openly, not as a hidden recipient. html: the message
  as cleaned HTML (from the editor; text is then its plain-text copy), sent as an HTML part with the same foot.
  schedule ({id, label}): a scheduled email (group_schedules.send_due). Its foot has two more stop links, for this
  scheduled email only and for all the group's scheduled emails (schedule_stop_link; stop_schedule_with_token),
  and its one-click header stops this scheduled email only. Neither takes the member out of the group.
  signature ({html, text}): the signature chosen for a scheduled email (2026-11-19, the owner's request: "Each
  schedule can have a different signature"), after the words and before the foot. card_attachment: the card is the
  leader's saved verse card attached to a message (2026-11-26): shown in the email and attached as a JPEG.
  copy_for: the address of a sender who is not the leader and ticked "Send me a copy" (email_copies.py), with no token:
  their copy, like the leader's own."""
  title = get_public_settings()["title"]
  site = site_link("").rstrip("?")
  email = EmailMessage()
  email["Subject"] = subject
  email["From"] = settings["from_address"]
  email["To"] = copy_for or (to_address if personal and to_address else (group["owner_email"] or settings["from_address"]))
  if group["owner_email"]:
    email["Reply-To"] = group["owner_email"]
  if personal:
    # A message to one member is not a group email: the leader's words only, and the signature chosen on the box
    # (2026-11-19) after them.
    if signature and signature.get("text"):
      text = f"{text}\n\n{signature['text']}"
      if html is not None:
        html += signature["html"]
    email.set_content(text + "\n")
    if html is not None:
      email.add_alternative(f"<html><body>{html}</body></html>", subtype="html")
    if card is not None:
      # The leader's saved verse card (2026-11-26): in the email and attached.
      message_cards.attach_card_file(email, card, text)
    return email
  if token:
    one_click = site.rstrip("/") + "/api/subscriptions/unsubscribe?token=" + (schedule_stop_token(token, schedule["id"]) if schedule else token)
    email["List-Unsubscribe"] = f"<{one_click}>"
    email["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
  if verse:
    lines = [verse["text"], verse["caption"], "", f"Read it in context: {verse_a_day.verse_link(verse['verse'])}"]
  else:
    lines = [text]
  if signature and signature.get("text"):
    lines += ["", signature["text"]]
    if html is not None:
      html += signature["html"]
  sender = group["owner_name"] or "the group's leader"
  lines += ["", "--"]
  if show_sent_by:
    lines.append(f"Sent by {sender} to the group “{group['name']}” through {title}: {site}")
  links = []
  if token:
    if schedule:
      links.append(site_link("unsubscribe=" + schedule_stop_token(token, schedule["id"])))
      lines.append(f"To stop this scheduled email ({schedule['label']}), open: {links[-1]}")
      links.append(site_link("unsubscribe=" + schedule_stop_token(token, "all")))
      lines.append(f"To stop all scheduled emails from this group, open: {links[-1]}")
      lines.append("You stay in the group, and still get the messages your leader sends.")
    links.append(site_link("unsubscribe=" + token))
    lines.append(f"To stop all messages from this group, open: {links[-1]}" if schedule else f"To stop messages from this group, open: {links[-1]}")
  else:
    whose = "This is your copy" if copy_for else "This is your copy as the group's leader"
    lines.append(f"{whose}: it went to {reached} member{'s' if reached != 1 else ''}, each as a hidden recipient.")
  email.set_content("\n".join(lines) + "\n")
  if html is not None:
    foot = "".join(f"<p>{escape(line)}</p>" for line in lines[len(lines) - lines[::-1].index("--"):])
    # Every stop link made a link in one pass, the longest first: the group's own stop address is the start of the
    # scheduled email's ones (...?unsubscribe=TOKEN and ...?unsubscribe=TOKEN.s12), so replacing them one after
    # the other put a link inside a link (found 2026-11-19).
    if links:
      addresses = re.compile("|".join(re.escape(escape(stop)) for stop in sorted(set(links), key=len, reverse=True)))
      foot = addresses.sub(lambda found: f'<a href="{found.group(0)}">{found.group(0)}</a>', foot)
    email.add_alternative(f"<html><body>{html}<hr>{foot}</body></html>", subtype="html")
  if verse:
    message_cards.attach_to_email(email, card, f"{verse['text']} {verse['caption']}", link=verse_a_day.verse_link(verse["verse"]), linked_lines=2)
  elif card is not None and card_attachment:
    message_cards.attach_card_file(email, card, text)
  elif card is not None:
    message_cards.attach_to_email(email, card, text)
  return email


def message_html(html: str) -> tuple[str, str]:
  """A message written in the editor (Drupal's CKEditor, text format group_email; the owner's request, 2026-11-17):
  cleaned like the contact form's messages (contact.check_rich_text: only its allowed tags, links only http(s) or
  mailto, no attributes). Returns (html, text): the HTML for the email and its plain-text copy for texts."""
  try:
    cleaned = check_rich_text(html, MESSAGE_LIMIT * 10, MESSAGE_LIMIT, "message", FormattedCleaner)
  except ContactProblem as problem:
    raise GroupProblem(str(problem)) from problem
  return cleaned["html"], cleaned["text"]


def _prepare(group: dict, kind: str, details: dict) -> tuple:
  """What a send of this kind says, from its details (see send): subject, text, verse, card, the words and link of
  its text message, and html (a message written in the editor: details["html"]; else None)."""
  if kind not in KINDS:
    raise GroupProblem("Unknown kind of message.")
  card = None
  verse = None
  if kind in ("verse", "picture"):
    card = message_cards.card_from_name(details.get("card", ""))
    if card is None:
      raise GroupProblem("The picture is no longer there (pictures are kept a week); make the preview again.")
  if kind == "verse":
    chosen = details.get("verse") or {}
    try:
      verse = day_cards.find_verse(str(chosen["translation"]), int(chosen["book"]), int(chosen["chapter"]), int(chosen["verse"]))
    except (KeyError, TypeError, ValueError):
      verse = None
    if verse is None:
      raise GroupProblem("The verse was not found; make the preview again.")
    subject = f"A verse for {group['name']}: {verse['reference']}"
    text = verse["text"]
    words, link = f"{verse['reference']}: {verse['text']}", verse_a_day.verse_link(verse["verse"])
  html = None
  if kind != "verse":
    subject = _one_line(details.get("subject", ""), "subject", SUBJECT_LIMIT)
    if kind == "message" and details.get("html") is not None:
      html, text = message_html(str(details["html"]))
    else:
      text = _text(details.get("text", ""), "message" if kind == "message" else "words for the picture", MESSAGE_LIMIT if kind == "message" else PICTURE_TEXT_LIMIT)
    words, link = f"{group['name']}: {subject}. {text}", ""
    if kind == "message":
      card = _saved_card(details)
      if card is not None and card.link:
        link = card.link
        text, html = _with_video_link(card, text, html)

  return subject, text, verse, card, words, link, html


def card_owner(details: dict) -> tuple[int, int] | None:
  """The saved verse card chosen (details["saved_card"]) and the site account it must belong to: the sender's,
  found from details["admin"] (their Drupal uid and email; saved_cards.account_for_admin), or, for a scheduled
  message, details["card_user_id"] (kept when it was set up; never taken from Drupal's input, which the tool strips).
  (user id, card id), None when no card was chosen; GroupProblem when it is not the sender's."""
  import saved_cards

  if not details.get("saved_card"):
    return None
  try:
    card_id = int(details["saved_card"])
    if details.get("card_user_id"):
      user_id = int(details["card_user_id"])
    else:
      admin = details.get("admin") or {}
      account = saved_cards.account_for_admin(int(admin.get("uid") or 0), str(admin.get("email") or ""))
      if account is None:
        raise GroupProblem("Your Drupal account is not linked to a site account, so it has no saved cards.")
      user_id = account["id"]
    saved_cards.get_card(user_id, card_id)
  except (TypeError, ValueError) as error:
    raise GroupProblem("That card could not be found.") from error
  except saved_cards.SavedCardProblem as problem:
    raise GroupProblem(f"The card could not be attached: {problem}") from problem
  return user_id, card_id


def video_owner(details: dict) -> tuple[int, int] | None:
  """The card video chosen (details["saved_video"]), as card_owner does for a card: (user id, video id) or None."""
  import card_videos

  try:
    return card_videos.chosen(details, details.get("card_user_id"))
  except card_videos.CardVideoProblem as problem:
    raise GroupProblem(str(problem)) from problem


def _with_video_link(card, text: str, html: str | None) -> tuple[str, str | None]:
  """The words of a message with a video, with its link after them (some mail programs hide pictures)."""
  if html is not None:
    html += f'<p><a href="{escape(card.link)}">Watch the video</a></p>'
  return f"{text}\n\nWatch the video: {card.link}", html


def _saved_card(details: dict):
  """The sender's own saved verse card for a message (card_owner), copied so a text can fetch it, or the picture of
  their card video (video_owner), whose link is the page that plays it; None without one."""
  import card_videos
  import saved_cards

  video = video_owner(details)
  if video is not None:
    try:
      return card_videos.message_card(*video)
    except card_videos.CardVideoProblem as problem:
      raise GroupProblem(str(problem)) from problem
  owner = card_owner(details)
  if owner is None:
    return None
  try:
    return saved_cards.card_for_sending(*owner)
  except saved_cards.SavedCardProblem as problem:
    raise GroupProblem(f"The card could not be attached: {problem}") from problem


def _chosen_members(details: dict) -> list[int] | None:
  """The members chosen on "Send it to" (group_members ids), or None for every member. An empty list is refused, so
  choosing nobody never means everybody."""
  if details.get("member_ids") is None:
    return None
  try:
    member_ids = [int(member_id) for member_id in details["member_ids"]]
  except (TypeError, ValueError) as error:
    raise GroupProblem("The people chosen could not be read.") from error
  if not member_ids:
    raise GroupProblem("Choose at least one person to send it to.")
  return member_ids


def send(
  group_id: int, kind: str, details: dict, sent_by: str, pause: float = PAUSE_BETWEEN_MEMBERS, schedule: dict | None = None,
  copy_to: list[str] | None = None,
) -> dict:
  """Sends one message to every member who has not stopped them. details: subject and text (message, picture),
  card (verse, picture: the name from the preview) and verse (verse: translation, book, chapter, verse).
  details["member_ids"]: only these members (the "Send it to" list; 2026-12-29); left out, every member. A scheduled
  email has details["left_out_member_ids"] instead: everyone but these, so later members are included.
  schedule ({id, label}): sent by a scheduled email, which also skips the members who stopped it or all the
  group's scheduled emails, and gives the others its own stop links (compose_email).
  copy_to: who else gets a copy ("Send me a copy", email_copies.py); the leader always has one.
  Returns how many were emailed, texted, skipped (not confirmed yet, or stopped) and failed, and with copy_to whether
  the copies went (copied)."""
  # "Add the “Sent by …” line" (2026-11-23): on unless the leader unticked it.
  show_sent_by = details.get("show_sent_by", True) is not False
  group = get_group(group_id)
  # A scheduled email's signature ({html, text}; group_schedules), in every copy of it; for one sent now, the one
  # chosen on Send a message (details["signature_id"], one of the leader's; 2026-11-26).
  signature = (schedule or {}).get("signature")
  if schedule is None and details.get("signature_id") not in (None, ""):
    signature = signature_words(leader_signature(group, details.get("signature_id")))
  subject, text, verse, card, words, link, html = _prepare(group, kind, details)
  card_attachment = kind == "message"
  member_ids = _chosen_members(details)

  with connect() as connection:
    members = connection.execute(
      """
      SELECT m.user_id, COALESCE(u.email, m.email), m.stop_token,
             m.stopped_at IS NOT NULL OR (%(schedule)s::int IS NOT NULL AND (m.schedules_stopped_at IS NOT NULL
               OR EXISTS (SELECT 1 FROM group_schedule_stops s WHERE s.member_id = m.id AND s.schedule_id = %(schedule)s))),
             m.user_id IS NULL OR ((u.email_verified_at IS NOT NULL OR u.phone_verified_at IS NOT NULL) AND u.disabled_at IS NULL)
      FROM group_members m LEFT JOIN users u ON u.id = m.user_id WHERE m.group_id = %(group)s AND u.disabled_at IS NULL
        AND (%(members)s::int[] IS NULL OR m.id = ANY(%(members)s::int[])) AND m.id <> ALL(%(left_out)s::int[]) ORDER BY m.id
      """,
      {
        "group": group_id, "schedule": schedule["id"] if schedule else None, "members": member_ids,
        "left_out": details.get("left_out_member_ids") or [],
      },
    ).fetchall()
  if member_ids is not None and not members:
    raise GroupProblem("None of the people chosen are in the group any more.")
  counts = {"emailed": 0, "texted": 0, "skipped": 0, "failed": 0}
  # Members reached by email, text or both (for the leader's copy).
  reached = 0
  # The addresses it was emailed to (the hidden recipients), for the copy kept (keep_copy).
  bcc = []
  settings = None
  for user_id, address, token, stopped, confirmed in members:
    address = pii.decrypt(address)
    if stopped or not confirmed:
      counts["skipped"] += 1
      continue

    def send_the_email(address=address, token=token):
      nonlocal settings
      if settings is None:
        settings = load_mail_settings()
      # The member is the hidden recipient; the To shows the leader.
      send_email(settings, compose_email(settings, group, token, subject, text, verse, card, schedule=schedule, html=html, signature=signature, show_sent_by=show_sent_by, card_attachment=card_attachment), [address])
      bcc.append(address)

    try:
      if user_id is None:
        # A contact: email only (nobody has their agreement to texts).
        send_the_email()
        counts["emailed"] += 1
        reached += 1
      else:
        sent = sms.deliver(user_id, send_the_email, words, link, card)
        counts["emailed"] += int(sent["email"])
        counts["texted"] += int(sent["text"])
        reached += int(sent["email"] or sent["text"])
    except Exception as problem:  # one member's failure never stops the others
      logger.error("Group %s message not sent to a member: %s: %s", group_id, type(problem).__name__, problem if isinstance(problem, MailUnavailable) else "")
      counts["failed"] += 1
    if pause:
      time.sleep(pause)

  # The leader's own copy, once per send (never one per member).
  leader_copy = False
  if group["owner_email"] and reached:
    try:
      if settings is None:
        settings = load_mail_settings()
      send_email(settings, compose_email(settings, group, None, subject, text, verse, card, reached, html=html, signature=signature, show_sent_by=show_sent_by, card_attachment=card_attachment), [group["owner_email"]])
      leader_copy = True
    except Exception as problem:
      logger.error("Group %s leader's copy not sent: %s", group_id, type(problem).__name__)

  if copy_to:
    counts["copied"] = reached > 0
    for address in copy_to if reached else []:
      try:
        if settings is None:
          settings = load_mail_settings()
        send_email(settings, compose_email(settings, group, None, subject, text, verse, card, reached, html=html, signature=signature, show_sent_by=show_sent_by, card_attachment=card_attachment, copy_for=address))
      except Exception as problem:
        logger.error("Group %s sender's copy not sent: %s", group_id, type(problem).__name__)
        counts["copied"] = False

  with connect() as connection:
    message_id = connection.execute(
      """
      INSERT INTO group_messages (group_id, kind, subject, text, sent_by, emailed, texted, skipped, failed)
      VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id
      """,
      (group_id, kind, subject, text, sent_by, counts["emailed"], counts["texted"], counts["skipped"], counts["failed"]),
    ).fetchone()[0]
    if bcc or leader_copy:
      # A member's copy (their stop code replaced), or the leader's when no member was emailed (texts only).
      copy = compose_email(
        settings, group, STOP_CODE_PLACEHOLDER if bcc else None, subject, text, verse, card, reached,
        schedule=schedule if bcc else None, html=html, signature=signature, show_sent_by=show_sent_by,
        card_attachment=card_attachment,
      )
      keep_copy(connection, message_id, copy, bcc, leader_copy)
  return counts


def send_test(group_id: int, kind: str, details: dict, schedule: dict | None = None) -> dict:
  """A test of a message (a scheduled email's "Send a test", group_schedules.send_test; added 2026-11-17 at the
  owner's request), sent **only to the group's leader** (their Drupal address, the group's Reply-To). It is
  **exactly** what a member gets (the owner's request: "I want to see EXACTLY what the users will see"): the same
  subject, words and foot, with schedule ({id, label}) its scheduled-email stop links, and the one-click header.
  The links carry a made-up member code that matches nobody, so they look like a member's
  but stop nothing. Email only (no texts), not recorded in the Sent table. Returns the address it went to."""
  group = get_group(group_id)
  if not group["owner_email"]:
    raise GroupProblem("The group's leader has no email address: set one on their Drupal account first.")
  subject, text, verse, card, _words, _link, html = _prepare(group, kind, details)
  try:
    settings = load_mail_settings()
    # A code shaped like a member's stop_token that belongs to no one (the stop page says "not valid").
    email = compose_email(
      settings, group, secrets.token_urlsafe(24), subject, text, verse, card, schedule=schedule, html=html,
      signature=(schedule or {}).get("signature"), show_sent_by=details.get("show_sent_by", True) is not False,
      card_attachment=kind == "message",
    )
    send_email(settings, email, [group["owner_email"]])
  except MailUnavailable as problem:
    raise GroupProblem(f"The test could not be sent: {problem}") from problem
  except Exception as problem:
    logger.error("Group %s test not sent: %s", group_id, type(problem).__name__)
    raise GroupProblem("The test could not be sent; try again later.") from problem
  return {"to": group["owner_email"]}


# --- signatures (admin_signatures; signatures.py) ---------------------------------------------------------


def leader_signature(group: dict, value) -> int | None:
  """The signature chosen for a scheduled email or Email a member (details["signature_id"]; 2026-11-19), checked to
  be one of the group leader's; None (or "") for none."""
  if value is None or value == "":
    return None
  if isinstance(value, str) and value.strip().isdigit():
    value = int(value.strip())
  if not isinstance(value, int) or isinstance(value, bool):
    raise GroupProblem("Choose one of the leader's signatures, or no signature.")
  with connect() as connection:
    found = connection.execute("SELECT 1 FROM admin_signatures WHERE id = %s AND owner_uid = %s", (value, group["owner_uid"])).fetchone()
  if found is None:
    raise GroupProblem("That signature is not one of the group leader's (it may have been deleted).")
  return value


def signature_words(signature_id: int | None) -> dict | None:
  """A signature as an email needs it ({html, text}), read when the email goes; None for none (or one deleted)."""
  if not signature_id:
    return None
  with connect() as connection:
    row = connection.execute("SELECT html, text FROM admin_signatures WHERE id = %s", (signature_id,)).fetchone()
  return {"html": row[0], "text": row[1]} if row else None


def email_member(
  group_id: int, member_id: int, text: str, sent_by: str, html: str | None = None, subject: str | None = None,
  signature: dict | None = None, card=None, copy_to: list[str] | None = None,
) -> dict:
  """A message from the leader to **one member** (the Email link in the group's member list; added 2026-11-17 at
  the owner's request). By email only, to that member alone: From the site, **To the member's own address** (no
  hidden recipients; 2026-11-18), Reply-To the leader, and only the leader's words, with no group foot or stop link
  (2026-11-18, the owner's request: "This is not a group email"). Refused
  for a member who stopped the group's messages or whose site address is not confirmed yet (a group send skips
  them too). No leader's copy. Recorded in the group's Sent table as a message "to one member" (never who).
  html (from the Drupal box's editor, CKEditor 5) is cleaned like the contact form's messages
  (contact.check_rich_text: only its allowed tags, links only http(s) or mailto, no attributes) and sent as HTML
  with a plain-text copy; without it, text is sent as plain text. card: the leader's saved verse card (a
  message_cards.MessageCard; 2026-11-26), shown in the email and attached. copy_to: who asked for a copy ("Send me a
  copy", email_copies.py). Returns the member (id, name), and with copy_to whether the copies went (copied)."""
  text, html = member_message(text, html)
  if card is not None and card.link:
    text, html = _with_video_link(card, text, html)
  group = get_group(group_id)
  address, token = member_recipient(group_id, member_id)
  subject = member_subject(group, subject)
  try:
    settings = load_mail_settings()
    # To the member openly (their address is the To, not a hidden recipient); replies go to the leader.
    email = compose_email(settings, group, token, subject, text, None, card, personal=True, html=html, to_address=address, signature=signature)
    send_email(settings, email)
  except MailUnavailable as problem:
    raise GroupProblem(f"The email could not be sent: {problem}") from problem
  except Exception as problem:
    logger.error("Group %s message to member %s not sent: %s", group_id, member_id, type(problem).__name__)
    raise GroupProblem("The email could not be sent; try again later.") from problem
  with connect() as connection:
    message_id = connection.execute(
      "INSERT INTO group_messages (group_id, kind, subject, text, sent_by, emailed) VALUES (%s, 'message', %s, %s, %s, 1) RETURNING id",
      (group_id, subject + " (to one member)", text, sent_by),
    ).fetchone()[0]
    copy = compose_email(settings, group, STOP_CODE_PLACEHOLDER, subject, text, None, card, personal=True, html=html, to_address=address, signature=signature)
    keep_copy(connection, message_id, copy, [], False)
  member = next(member for member in group["members"] if member["id"] == member_id)
  answer = {"id": member["id"], "name": member["name"]}
  if copy_to:
    note = f"This is your copy of the message sent to {member['name'] or address}."
    answer["copied"] = all([email_copies.send(send_email, settings, email, copy_address, note) for copy_address in copy_to])
  return answer


def member_message(text: str, html: str | None) -> tuple[str, str | None]:
  """A message to one member, checked: (text, html). html (the editor's) is cleaned like the contact form's and
  text becomes its plain-text copy; without it, text is checked as plain text."""
  if html is not None:
    try:
      cleaned = check_rich_text(html, MESSAGE_LIMIT * 10, MESSAGE_LIMIT, "message", FormattedCleaner)
    except ContactProblem as problem:
      raise GroupProblem(str(problem)) from problem
    return cleaned["text"], cleaned["html"]
  return _text(text, "message", MESSAGE_LIMIT), None


def member_subject(group: dict, typed: str | None = None) -> str:
  """The subject of a message to one member: the one the leader typed in the box's Subject (added 2026-11-18 at the
  owner's request), checked as one line of plain text, else "A message from <the leader> (<the group>)" (which the
  box starts with)."""
  chosen = _one_line(typed or "", "subject", SUBJECT_LIMIT, required=False)
  if chosen:
    return chosen
  sender = group["owner_name"] or "your group's leader"
  return f"A message from {sender} ({group['name']})"


def member_recipient(group_id: int, member_id: int) -> tuple[str, str]:
  """The address and stop token of a member who can be emailed now; raises GroupProblem saying why not (closed
  account, stopped the group's messages, no email address, address not confirmed)."""
  with connect() as connection:
    row = connection.execute(
      """
      SELECT COALESCE(u.email, m.email), m.stop_token, m.stopped_at IS NOT NULL,
             m.user_id IS NULL OR (u.email_verified_at IS NOT NULL OR u.phone_verified_at IS NOT NULL), u.disabled_at IS NOT NULL
      FROM group_members m LEFT JOIN users u ON u.id = m.user_id WHERE m.id = %s AND m.group_id = %s
      """,
      (member_id, group_id),
    ).fetchone()
  if row is None:
    raise GroupProblem("That member is not in the group (they may have been removed).")
  address, token, stopped, confirmed, closed = row
  address = pii.decrypt(address)
  if closed:
    raise GroupProblem("This member closed their account, so nothing can be sent to them.")
  if stopped:
    raise GroupProblem("This member stopped the group's messages, so nothing can be sent to them.")
  if address is None:
    raise GroupProblem("This member's account has no email address (they log in with their phone), so it cannot be emailed.")
  if not confirmed:
    raise GroupProblem("This member has not confirmed their email address yet, so nothing can be sent to them.")
  return address, token


def send_prayer_request(
  group_id: int, share_with: str, author_id: int, author_name: str, author_email: str, title: str, text: str,
  pause: float = PAUSE_BETWEEN_MEMBERS, copy_to_author: bool = False, member_ids: list[int] | None = None,
) -> dict:
  """A Prayer Wall request its author chose to email to their group ("Email <group>": every member but the author,
  each the way they chose, as a group message) or to its leader ("Email <group> leader": the leader's address
  only). Sent at once; the request is private on the site. Reply-To is the author, so answers go to them; the To
  shows the leader and members are hidden recipients, as for every group email. Recorded in the group's Sent
  table (the subject only: the request is private). member_ids: only these members ("Send the email to"), else every
  member; the leader's own copy goes either way. copy_to_author: "Send me a copy" (email_copies.py), once it reached
  someone. Returns the counts."""
  group = get_group(group_id)
  title_line = get_public_settings()["title"]
  site = site_link("").rstrip("?")
  subject = f"Prayer request from {author_name}: {title}"[:SUBJECT_LIMIT]
  to_whom = f"the group “{group['name']}”" if share_with == "group" else f"you, the leader of “{group['name']}”"

  def compose(settings: dict, token: str | None) -> EmailMessage:
    email = EmailMessage()
    email["Subject"] = subject
    email["From"] = settings["from_address"]
    email["To"] = group["owner_email"] or settings["from_address"]
    if author_email:
      email["Reply-To"] = author_email
    lines = [
      text.strip(),
      "",
      "--",
      f"{author_name} sent this prayer request from the Prayer Wall of {title_line} to {to_whom}. It is private on "
      "the site. Reply to this email to answer them.",
      site,
    ]
    if token:
      one_click = site.rstrip("/") + "/api/subscriptions/unsubscribe?token=" + token
      email["List-Unsubscribe"] = f"<{one_click}>"
      email["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
      lines.append(f"To stop messages from this group, open: {site_link('unsubscribe=' + token)}")
    email.set_content("\n".join(lines) + "\n")
    return email

  counts = {"emailed": 0, "texted": 0, "skipped": 0, "failed": 0}
  # The addresses it was emailed to as hidden recipients, and whether the leader's address got it (keep_copy).
  bcc = []
  leader_copy = False
  settings = None

  def mail_settings() -> dict:
    nonlocal settings
    if settings is None:
      settings = load_mail_settings()
    return settings

  if share_with == "leader":
    if not group["owner_email"]:
      counts["skipped"] = 1
    else:
      try:
        send_email(mail_settings(), compose(mail_settings(), None), [group["owner_email"]])
        counts["emailed"] = 1
        leader_copy = True
      except Exception as problem:
        logger.error("Prayer request to group %s's leader not sent: %s", group_id, type(problem).__name__)
        counts["failed"] = 1
  else:
    with connect() as connection:
      members = connection.execute(
        """
        SELECT m.user_id, COALESCE(u.email, m.email), m.stop_token, m.stopped_at IS NOT NULL,
               m.user_id IS NULL OR ((u.email_verified_at IS NOT NULL OR u.phone_verified_at IS NOT NULL) AND u.disabled_at IS NULL)
        FROM group_members m LEFT JOIN users u ON u.id = m.user_id
        WHERE m.group_id = %s AND m.user_id IS DISTINCT FROM %s AND u.disabled_at IS NULL
          AND (%s::int[] IS NULL OR m.id = ANY(%s::int[])) ORDER BY m.id
        """,
        (group_id, author_id, member_ids, member_ids),
      ).fetchall()
    for user_id, address, token, stopped, confirmed in members:
      address = pii.decrypt(address)
      if stopped or not confirmed:
        counts["skipped"] += 1
        continue

      def send_the_email(address=address, token=token):
        send_email(mail_settings(), compose(mail_settings(), token), [address])
        bcc.append(address)

      try:
        if user_id is None:
          send_the_email()
          counts["emailed"] += 1
        else:
          sent = sms.deliver(user_id, send_the_email, f"Prayer request from {author_name}: {title}. {text}")
          counts["emailed"] += int(sent["email"])
          counts["texted"] += int(sent["text"])
      except Exception as problem:
        logger.error("Prayer request to group %s not sent to a member: %s", group_id, type(problem).__name__)
        counts["failed"] += 1
      if pause:
        time.sleep(pause)
    # The leader's copy, as for every message to the group.
    if group["owner_email"] and counts["emailed"] + counts["texted"]:
      try:
        send_email(mail_settings(), compose(mail_settings(), None), [group["owner_email"]])
        leader_copy = True
      except Exception as problem:
        logger.error("Prayer request: group %s leader's copy not sent: %s", group_id, type(problem).__name__)

  if copy_to_author and author_email and counts["emailed"] + counts["texted"]:
    went_to = f"the group “{group['name']}”" if share_with == "group" else f"the leader of “{group['name']}”"
    try:
      email_copies.send(send_email, mail_settings(), compose(mail_settings(), None), author_email, f"This is your copy of what went to {went_to}.")
    except MailUnavailable as problem:
      logger.error("Prayer request: the author's copy not sent: %s", type(problem).__name__)

  with connect() as connection:
    message_id = connection.execute(
      """
      INSERT INTO group_messages (group_id, kind, subject, text, sent_by, emailed, texted, skipped, failed)
      VALUES (%s, 'message', %s, '', %s, %s, %s, %s, %s) RETURNING id
      """,
      (group_id, subject + (" (to the leader)" if share_with == "leader" else ""), f"Prayer Wall ({author_name})",
       counts["emailed"], counts["texted"], counts["skipped"], counts["failed"]),
    ).fetchone()[0]
    if bcc or leader_copy:
      # To the leader only, the leader's email is the one kept (bcc empty: it went to its To alone, and
      # leader_copy is false, as there was no separate copy); else a member's, their stop code replaced.
      copy = compose(mail_settings(), STOP_CODE_PLACEHOLDER if bcc else None)
      keep_copy(connection, message_id, copy, bcc, leader_copy and share_with == "group")
  return counts


def list_sent(group_id: int, limit: int = 20) -> list[dict]:
  """The group's latest messages, newest first."""
  with connect() as connection:
    rows = connection.execute(
      """
      SELECT kind, subject, text, sent_by, emailed, texted, skipped, failed, sent_at, id,
             EXISTS (SELECT 1 FROM group_message_copies c WHERE c.message_id = group_messages.id)
      FROM group_messages WHERE group_id = %s ORDER BY sent_at DESC, id DESC LIMIT %s
      """,
      (group_id, limit),
    ).fetchall()
  return [
    {"kind": row[0], "subject": row[1], "text": row[2], "sent_by": row[3], "emailed": row[4], "texted": row[5],
     "skipped": row[6], "failed": row[7], "sent_at": row[8].isoformat(), "id": row[9], "has_copy": row[10]}
    for row in rows
  ]


def keep_copy(connection, message_id: int, email: EmailMessage, bcc: list[str], leader_copy: bool) -> None:
  """Keeps a copy of a sent group email (group_message_copies; the owner's request, 2026-11-18): its From, To,
  Reply-To and Subject, bcc (the addresses it was emailed to, each as a hidden recipient of its own copy),
  leader_copy (the leader also got their own copy), and its plain-text and HTML parts. email is one member's copy
  made with STOP_CODE_PLACEHOLDER as the stop code (the leader's when no member was emailed); a picture shown by
  cid: in the HTML is kept in it as a data: address, since the card files are deleted after a week. A failure is
  logged and goes no further: the email has gone and its Sent row is kept (a savepoint undoes only the copy)."""
  try:
    with connection.transaction():
      _insert_copy(connection, message_id, email, bcc, leader_copy)
  except Exception as problem:
    logger.error("Group message %s: no copy kept: %s", message_id, type(problem).__name__)


def _insert_copy(connection, message_id: int, email: EmailMessage, bcc: list[str], leader_copy: bool) -> None:
  plain = email.get_body(preferencelist=("plain",))
  rich = email.get_body(preferencelist=("html",))
  html = rich.get_content() if rich is not None else None
  if html is not None:
    import base64

    for part in email.walk():
      content_id = (part.get("Content-ID") or "").strip("<> ")
      if content_id and part.get_content_maintype() == "image":
        data = f"data:{part.get_content_type()};base64," + base64.b64encode(part.get_content()).decode()
        html = html.replace(f"cid:{content_id}", data)
  connection.execute(
    """
    INSERT INTO group_message_copies (message_id, from_address, to_address, reply_to, bcc, leader_copy, subject, text, html)
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
    """,
    # The addresses are kept encrypted (pii.py).
    (message_id, pii.encrypt(str(email["From"] or "")), pii.encrypt(str(email["To"] or "")),
     pii.encrypt(str(email["Reply-To"] or "")), pii.encrypt_list(list(bcc)), leader_copy,
     str(email["Subject"] or ""), plain.get_content() if plain is not None else "", html),
  )


def get_copy(group_id: int, message_id: int) -> dict:
  """The copy kept of one sent email of this group (keep_copy), with the Sent table's details of it. Raises
  GroupProblem when the message is not the group's or has no copy (sent before copies were kept)."""
  with connect() as connection:
    row = connection.execute(
      """
      SELECT m.id, m.kind, m.sent_by, m.sent_at, m.emailed, m.texted, m.skipped, m.failed,
             c.from_address, c.to_address, c.reply_to, c.bcc, c.leader_copy, c.subject, c.text, c.html
      FROM group_messages m JOIN group_message_copies c ON c.message_id = m.id
      WHERE m.id = %s AND m.group_id = %s
      """,
      (message_id, group_id),
    ).fetchone()
  if row is None:
    raise GroupProblem("There is no copy of that email (only emails sent since November 18, 2026 have one).")
  return {
    "id": row[0], "kind": row[1], "sent_by": row[2], "sent_at": row[3].isoformat(), "emailed": row[4], "texted": row[5],
    "skipped": row[6], "failed": row[7], "from": pii.decrypt(row[8]), "to": pii.decrypt(row[9]),
    "reply_to": pii.decrypt(row[10]), "bcc": pii.decrypt_list(row[11]),
    "leader_copy": row[12], "subject": row[13], "text": row[14], "html": row[15],
    "stop_code_placeholder": STOP_CODE_PLACEHOLDER,
  }


# Notices and notes (added 2026-12-03 at the owner's request: "send notices to all users in a group" and "add a note
# for a specific user that persists ... while we are talking" on a call).

NOTE_LIMIT = 5_000
MAX_NOTES_PER_MEMBER = 2_000


def send_notice(group_id: int, message, level: str, sent_by: str, dates: dict | None = None) -> dict:
  """A notice to the group: a member message (member_messages, the banner at the top of the Welcome page) for each
  member with an open site account who has not stopped the group's messages. Contacts have no account, so they get
  nothing (counted). Nothing is emailed or texted. Recorded in the Sent table as kind 'notice', its subject the
  start of the words and emailed the number of accounts it was left for. dates may hold effective_on, expires_on and
  timezone (member_messages.dates), and saved_video with admin (video_owner). Returns {sent, contacts, skipped}."""
  import member_messages

  group = get_group(group_id)
  video = video_owner({"saved_video": (dates or {}).get("saved_video"), "admin": (dates or {}).get("admin")})
  with connect() as connection:
    rows = connection.execute(
      """
      SELECT m.user_id, m.stopped_at IS NOT NULL
      FROM group_members m LEFT JOIN users u ON u.id = m.user_id WHERE m.group_id = %s AND u.disabled_at IS NULL
      """,
      (group_id,),
    ).fetchall()
  user_ids = [row[0] for row in rows if row[0] is not None and not row[1]]
  contacts = sum(1 for row in rows if row[0] is None)
  sender = f"{' '.join((sent_by or '').split())} ({group['name']})"
  try:
    when = member_messages.dates(dates or {})
    sent = member_messages.send_to_group(group_id, user_ids, message, sent_by, sender, level, when, len(rows) - len(user_ids), video[1] if video else None)
  except member_messages.MessageProblem as problem:
    raise GroupProblem(str(problem)) from problem
  return {"sent": sent, "contacts": contacts, "skipped": len(rows) - contacts - sent}


def _note_member(connection, group_id: int, member_id: int) -> None:
  if connection.execute("SELECT 1 FROM group_members WHERE id = %s AND group_id = %s", (member_id, group_id)).fetchone() is None:
    raise GroupProblem("That member is not in the group (they may have been removed).")


def _describe_note(row) -> dict:
  return {"id": row[0], "text": row[1], "written_by": row[2], "created_at": row[3].isoformat()}


def list_member_notes(group_id: int, member_id: int) -> list[dict]:
  """The leader's notes on one member of this group, newest first (notes are per person per group)."""
  with connect() as connection:
    _note_member(connection, group_id, member_id)
    rows = connection.execute(
      "SELECT id, text, written_by, created_at FROM group_member_notes WHERE member_id = %s ORDER BY created_at DESC, id DESC",
      (member_id,),
    ).fetchall()
  return [_describe_note(row) for row in rows]


def add_member_note(group_id: int, member_id: int, text: str, written_by: str) -> dict:
  """Adds a dated note on one member of this group (plain text, its lines kept). Returns the note."""
  text = CONTROL_CHARACTERS.sub("", str(text or "").replace("\r\n", "\n")).strip()
  if not text:
    raise GroupProblem("Please write the note.")
  if len(text) > NOTE_LIMIT:
    raise GroupProblem(f"A note can be at most {NOTE_LIMIT:,} characters.")
  with connect() as connection:
    _note_member(connection, group_id, member_id)
    count = connection.execute("SELECT count(*) FROM group_member_notes WHERE member_id = %s", (member_id,)).fetchone()[0]
    if count >= MAX_NOTES_PER_MEMBER:
      raise GroupProblem(f"This member already has {MAX_NOTES_PER_MEMBER:,} notes.")
    row = connection.execute(
      "INSERT INTO group_member_notes (member_id, text, written_by) VALUES (%s, %s, %s) RETURNING id, text, written_by, created_at",
      (member_id, text, " ".join((written_by or "").split())[:200]),
    ).fetchone()
  return _describe_note(row)


def delete_member_note(group_id: int, member_id: int, note_id: int) -> dict:
  """Deletes one note (a mistake typed on a call)."""
  with connect() as connection:
    _note_member(connection, group_id, member_id)
    row = connection.execute(
      "DELETE FROM group_member_notes WHERE id = %s AND member_id = %s RETURNING id, text, written_by, created_at",
      (note_id, member_id),
    ).fetchone()
  if row is None:
    raise GroupProblem("That note is gone already.")
  return _describe_note(row)


def all_member_notes(group_id: int) -> list[dict]:
  """Every note on the members of one group (the group's Member notes page; 2026-12-03, the owner's request: first
  for all groups, then "only ... for a specific group"), one entry per member. Closed accounts are left out, like
  every list but Site users. People by name; each person's notes newest first."""
  with connect() as connection:
    rows = connection.execute(
      """
      SELECT m.user_id, m.email_lookup,
             CASE WHEN m.user_id IS NULL THEN m.name
                  ELSE COALESCE(NULLIF(trim(concat_ws(' ', u.first_name, u.last_name)), ''), m.name, '') END,
             COALESCE(u.email, m.email), g.id, g.name, m.id, n.id, n.text, n.written_by, n.created_at
      FROM group_member_notes n JOIN group_members m ON m.id = n.member_id JOIN member_groups g ON g.id = m.group_id
      LEFT JOIN users u ON u.id = m.user_id
      WHERE m.group_id = %s AND u.disabled_at IS NULL
      ORDER BY n.created_at DESC, n.id DESC
      """,
      (group_id,),
    ).fetchall()
  people = {}
  for user_id, lookup, name, email, group_id, group_name, member_id, note_id, text, written_by, created_at in rows:
    key = member_id
    person = people.setdefault(key, {
      "member_id": member_id, "user_id": user_id, "is_account": user_id is not None, "name": name or "", "email": pii.decrypt(email) or "",
      "notes": [],
    })
    person["notes"].append({
      "id": note_id, "group_id": group_id, "group_name": group_name, "member_id": member_id,
      "text": text, "written_by": written_by, "created_at": created_at.isoformat(),
    })
  return sorted(people.values(), key=lambda person: (person["name"] or person["email"]).lower())
