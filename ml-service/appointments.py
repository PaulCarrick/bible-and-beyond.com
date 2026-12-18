"""Appointments between members (the scheduler; added 2026-12-04 at the owner's request).

A logged-in member (the organizer) makes an appointment on the Appointments page: a title, a date and time in a time
zone, how long, an optional note (the editor) and an optional reminder, and who: other members chosen by name (never
an address) and groups the organizer is in (every member of the group with an open account; not those who stopped
the group's messages). Each person is marked required or optional. The owner's choices:

- Each invitee answers for themselves (Confirm or Decline); one decline changes nothing for the others.
- The organizer chooses the reminder (none, or a time before); it goes to the organizer and to everyone who has not
  declined, the way each chose (email, text or both).
- An invitee may propose another time (Reschedule). The organizer decides: accepting moves the appointment and asks
  everyone to confirm the new time; declining keeps it.
- The page also lists the member's scheduled tasks (My schedule).

Invitations, answers, proposals, cancellations and reminders reach each member the way they chose (sms.deliver:
email to a confirmed address, a text, or both); closed accounts are never invited or sent anything.

The links in an invitation (Confirm, Decline) and in a proposal (Accept, Decline) go to the API itself, not the
site, and need no login: GET /appointment-answer and /appointment-proposal show a small page with a button, and only
the button's POST changes anything. Mail scanners open (GET) every link in an email, so a bare GET must never answer
for the member. "Propose another time" opens the Appointments page, which needs a login.
"""

import logging
import os
import re
import secrets
import shutil
import time
from pathlib import Path
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
from html import escape
from urllib.parse import urlencode, urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import message_files
import pii
import sms
from contact import ContactProblem, MailUnavailable, check_rich_text, load_mail_settings, send_email
from search import connect
from site_settings import get_public_settings

logger = logging.getLogger(__name__)

LOCK_NUMBER = 7281006
TITLE_LIMIT = 200
NOTE_HTML_LIMIT = 20_000
NOTE_TEXT_LIMIT = 5_000
MESSAGE_LIMIT = 500
# Most proposals one invitation may make in a day (through the page or the link).
PROPOSALS_PER_DAY = 5
# Most people one appointment may invite (a group's members counted one by one), and most coming appointments one
# member may organize at once.
MAX_INVITEES = 200
MAX_COMING = 100
# How far ahead an appointment may be.
DAYS_AHEAD = 730
# The lengths and reminders the page offers (minutes).
DURATIONS = (15, 30, 45, 60, 90, 120, 180, 240, 480)
REMINDERS = (15, 60, 1440, 2880, 10080)
# Past appointments stay listed this long.
PAST_DAYS = 30
# Attachments (the owner's request, 2026-12-04): the Message a day rules (message_files: PDF, pictures, Word, Excel,
# PowerPoint, plain text; at most 5 files and 10 MB together, each checked by its first bytes). The page sends each
# file in parts under nginx's 1 MB request limit; they wait in pending/ until the appointment is made.
UPLOAD_PART_BYTES = 900_000
UPLOAD_KEY = re.compile(r"^[A-Za-z0-9_-]{22}$")
# Kept until this many days after the appointment; waiting uploads for a day.
FILE_KEEP_DAYS = 30
# A pause between members when many are told at once.
PAUSE_SECONDS = 0.3

_NAME = "COALESCE(NULLIF(concat_ws(' ', {table}.first_name, {table}.last_name), ''), 'A member')"


class AppointmentProblem(Exception):
  """Something the site refuses, with words fit to show the member; status_code is the HTTP answer."""

  def __init__(self, message: str, status_code: int = 422):
    super().__init__(message)
    self.status_code = status_code


# --- words and addresses -----------------------------------------------------------------------------------


def api_address(path: str) -> str:
  """An address on the API (where the no-login answer links go). PUBLIC_API_URL when set (local development, where
  the API is on its own port), else SITE_URL followed by /api, as nginx serves it."""
  base = os.environ.get("PUBLIC_API_URL") or sms.site_address("/api")
  return base.rstrip("/") + path


def page_address(query: str = "") -> str:
  return sms.site_address("/appointments") + (f"?{query}" if query else "")


def when_label(starts_at: datetime, zone_name: str) -> str:
  """"Sunday, December 7, 2026 at 9:00 AM PST" in the appointment's own time zone."""
  local = starts_at.astimezone(ZoneInfo(zone_name))
  hour = local.hour % 12 or 12
  return f"{local.strftime('%A, %B')} {local.day}, {local.year} at {hour}:{local.minute:02d} {'AM' if local.hour < 12 else 'PM'} {local.strftime('%Z')}"


def length_label(minutes: int) -> str:
  if minutes < 60:
    return f"{minutes} minutes"
  hours, rest = divmod(minutes, 60)
  words = "1 hour" if hours == 1 else f"{hours} hours"
  return words + (f" {rest} minutes" if rest else "")


def reminder_label(minutes: int | None) -> str:
  if not minutes:
    return "No reminder"
  if minutes < 60:
    return f"{minutes} minutes before"
  if minutes < 1440:
    return "1 hour before" if minutes == 60 else f"{minutes // 60} hours before"
  if minutes == 10080:
    return "1 week before"
  return "1 day before" if minutes == 1440 else f"{minutes // 1440} days before"


def _site_title() -> str:
  return get_public_settings()["title"]


# --- attachments ----------------------------------------------------------------------------------------


def files_folder() -> Path:
  """Where attached files are kept (APPOINTMENT_FILES_FOLDER overrides it; git- and docker-ignored with data/; not
  in the backups)."""
  return Path(os.environ.get("APPOINTMENT_FILES_FOLDER", Path(__file__).resolve().parent / "data" / "appointment-files"))


def _pending_path(user_id: int, upload: str) -> Path:
  if not UPLOAD_KEY.match(str(upload or "")):
    raise AppointmentProblem("That file upload was not found. Please choose the file again.")
  return files_folder() / "pending" / f"{int(user_id)}-{upload}"


def upload_part(user_id: int, upload: str, part: int, data: bytes) -> dict:
  """Takes one part of a file being attached (part 0 starts it and makes its key). Answers {"upload", "size"}."""
  if len(data) > UPLOAD_PART_BYTES:
    raise AppointmentProblem("That part of the file is too large.", 413)
  if part == 0:
    remove_old_uploads()
    upload = secrets.token_urlsafe(16)
    path = _pending_path(user_id, upload)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
  else:
    path = _pending_path(user_id, upload)
    if not path.is_file():
      raise AppointmentProblem("That file upload was not found. Please choose the file again.", 404)
    if path.stat().st_size + len(data) > message_files.MAX_TOTAL_BYTES:
      path.unlink(missing_ok=True)
      raise AppointmentProblem(f"The files can be at most {message_files.MAX_TOTAL_BYTES // (1024 * 1024)} MB together.", 413)
    with path.open("ab") as file:
      file.write(data)
  return {"upload": upload, "size": path.stat().st_size}


def _checked_files(user_id: int, chosen) -> list[dict]:
  """The uploads chosen for a new appointment ([{"upload", "name"}]), checked: each the user's own, of a kind that
  may be attached, MAX_FILES at most and MAX_TOTAL_BYTES together."""
  if not chosen:
    return []
  if not isinstance(chosen, list) or len(chosen) > message_files.MAX_FILES:
    raise AppointmentProblem(f"Attach at most {message_files.MAX_FILES} files.")
  checked, total = [], 0
  for each in chosen:
    path = _pending_path(user_id, (each or {}).get("upload"))
    name = message_files._safe_name((each or {}).get("name"))
    if not path.is_file():
      raise AppointmentProblem(f"“{name}” was not uploaded. Please choose it again.")
    try:
      media_type = message_files._check(path, name)
    except message_files.AttachmentProblem as problem:
      raise AppointmentProblem(str(problem))
    total += path.stat().st_size
    checked.append({"path": path, "name": name, "media_type": media_type, "size": path.stat().st_size})
  if total > message_files.MAX_TOTAL_BYTES:
    raise AppointmentProblem(f"The files can be at most {message_files.MAX_TOTAL_BYTES // (1024 * 1024)} MB together.")
  return checked


def _keep_files(connection, appointment_id: int, checked: list[dict]) -> None:
  target = files_folder() / str(appointment_id)
  target.mkdir(parents=True, exist_ok=True)
  for each in checked:
    stored = secrets.token_urlsafe(16)
    shutil.move(str(each["path"]), target / stored)
    connection.execute(
      "INSERT INTO appointment_files (appointment_id, name, media_type, size_bytes, stored_name) VALUES (%s, %s, %s, %s, %s)",
      (appointment_id, each["name"], each["media_type"], each["size"], stored),
    )


def _files(connection, appointment_id: int) -> list[dict]:
  rows = connection.execute(
    "SELECT id, name, media_type, size_bytes, stored_name FROM appointment_files WHERE appointment_id = %s ORDER BY id",
    (appointment_id,),
  ).fetchall()
  return [{"id": row[0], "name": row[1], "media_type": row[2], "size": row[3], "_stored": row[4]} for row in rows]


def _public_files(files: list[dict]) -> list[dict]:
  return [{key: value for key, value in each.items() if not key.startswith("_")} for each in files]


def _file_path(appointment_id: int, file: dict) -> Path:
  return files_folder() / str(appointment_id) / file["_stored"]


def file_for_member(user_id: int, appointment_id: int, file_id: int) -> dict:
  """An attached file for its organizer or someone invited (the page). Answers {path, name, media_type}."""
  with connect() as connection:
    allowed = connection.execute(
      """SELECT 1 FROM appointments a WHERE a.id = %s AND (a.organizer_id = %s OR EXISTS (
        SELECT 1 FROM appointment_invitations i WHERE i.appointment_id = a.id AND i.user_id = %s))""",
      (appointment_id, user_id, user_id),
    ).fetchone()
    files = _files(connection, appointment_id) if allowed else []
  return _found_file(appointment_id, files, file_id)


def _appointment_of_token(connection, token: str) -> int | None:
  """The appointment a link's token belongs to: an invitee's (appointment_invitations.token) or the organizer's own
  copy (appointments.organizer_token, which shows the same pages but answers for nobody); None for a link that is no
  good or a closed account's."""
  row = connection.execute(
    """SELECT i.appointment_id FROM appointment_invitations i JOIN users u ON u.id = i.user_id
    WHERE i.token = %s AND u.disabled_at IS NULL
    UNION ALL
    SELECT a.id FROM appointments a JOIN users o ON o.id = a.organizer_id
    WHERE a.organizer_token = %s AND o.disabled_at IS NULL
    LIMIT 1""",
    (token or "", token or ""),
  ).fetchone()
  return row[0] if row else None


def is_organizer_token(token: str) -> bool:
  """Whether a link is from the organizer's copy (its buttons answer for nobody)."""
  with connect() as connection:
    return connection.execute("SELECT 1 FROM appointments WHERE organizer_token = %s", (token or "",)).fetchone() is not None


def file_by_token(token: str, file_id: int) -> dict:
  """An attached file through an invitation's link, or the organizer's copy (no login): that appointment's files only."""
  with connect() as connection:
    appointment_id = _appointment_of_token(connection, token)
    files = _files(connection, appointment_id) if appointment_id else []
  return _found_file(appointment_id or 0, files, file_id)


def _found_file(appointment_id: int, files: list[dict], file_id: int) -> dict:
  file = next((each for each in files if each["id"] == file_id), None)
  path = _file_path(appointment_id, file) if file else None
  if path is None or not path.is_file():
    raise AppointmentProblem("That file was not found. It may have been removed after the appointment.", 404)
  return {"path": path, "name": file["name"], "media_type": file["media_type"]}


def remove_old_uploads(now: float | None = None) -> None:
  """Deletes uploads left waiting over a day (a form never sent)."""
  now = now or time.time()
  for path in (files_folder() / "pending").glob("*"):
    if path.is_file() and now - path.stat().st_mtime > 86400:
      path.unlink(missing_ok=True)


def remove_old_files(now: datetime | None = None) -> int:
  """Deletes the files (and rows) of appointments over FILE_KEEP_DAYS past, and folders of appointments that no
  longer exist (a deleted account). Returns how many folders went."""
  now = now or datetime.now(timezone.utc)
  with connect() as connection:
    connection.execute(
      """DELETE FROM appointment_files f USING appointments a
      WHERE a.id = f.appointment_id AND a.starts_at < %s""",
      (now - timedelta(days=FILE_KEEP_DAYS),),
    )
    keep = {row[0] for row in connection.execute("SELECT DISTINCT appointment_id FROM appointment_files").fetchall()}
  removed = 0
  root = files_folder()
  if root.is_dir():
    for folder in root.iterdir():
      if folder.is_dir() and folder.name.isdigit() and int(folder.name) not in keep:
        shutil.rmtree(folder, ignore_errors=True)
        removed += 1
  remove_old_uploads()
  return removed


# --- reading what was chosen -------------------------------------------------------------------------------


def _zone(name) -> ZoneInfo:
  try:
    return ZoneInfo(str(name or ""))
  except (ZoneInfoNotFoundError, ValueError):
    raise AppointmentProblem("Choose a time zone.")


def _moment(day, hour_minute, zone_name, now: datetime) -> tuple[datetime, str]:
  """The moment a date ("2026-12-07"), a time ("09:00") and a time zone name give, checked to be coming."""
  zone = _zone(zone_name)
  try:
    calendar_day = date.fromisoformat(str(day))
  except ValueError:
    raise AppointmentProblem("Choose a date.")
  try:
    hour, minute = (int(part) for part in str(hour_minute).split(":"))
    moment = datetime(calendar_day.year, calendar_day.month, calendar_day.day, hour, minute, tzinfo=zone)
  except ValueError:
    raise AppointmentProblem("Choose a time.")
  if moment <= now:
    raise AppointmentProblem("Choose a date and time that has not passed yet.")
  if moment > now + timedelta(days=DAYS_AHEAD):
    raise AppointmentProblem("Choose a date within the next two years.")
  return moment, str(zone_name)


def _title(value) -> str:
  title = " ".join(str(value or "").split())
  if not title:
    raise AppointmentProblem("Give the appointment a title.")
  if len(title) > TITLE_LIMIT:
    raise AppointmentProblem(f"The title can be at most {TITLE_LIMIT} characters.")
  return title


def _note(value) -> dict:
  html = (value or {}).get("html", "") if isinstance(value, dict) else ""
  if not isinstance(html, str) or not html.strip():
    return {"html": "", "text": ""}
  try:
    return check_rich_text(html, NOTE_HTML_LIMIT, NOTE_TEXT_LIMIT, "note")
  except ContactProblem as problem:
    if str(problem).startswith("Please write something"):
      return {"html": "", "text": ""}
    raise AppointmentProblem(str(problem))


def _whole_number(value):
  if isinstance(value, bool):
    return None
  if isinstance(value, int):
    return value
  if isinstance(value, str) and value.strip().isdigit():
    return int(value.strip())
  return None


# --- who may be invited ------------------------------------------------------------------------------------


def people(viewer_id: int) -> list[dict]:
  """The members one may invite by name: the other open accounts that have a name ({id, name}; never an address)."""
  with connect() as connection:
    return _people_for(connection, viewer_id)


def _people_for(connection, viewer_id: int) -> list[dict]:
  name = _NAME.format(table="users")
  rows = connection.execute(
    f"""SELECT id, {name} FROM users
    WHERE disabled_at IS NULL AND id <> %s AND NULLIF(concat_ws(' ', first_name, last_name), '') IS NOT NULL
    ORDER BY lower({name}), id""",
    (viewer_id,),
  ).fetchall()
  return [{"id": row[0], "name": row[1]} for row in rows]


def groups(viewer_id: int) -> list[dict]:
  """The groups the member is in (as their site account), each with the others in it who can be invited, by name
  (never an address): the open accounts that have not stopped the group's messages. The form lists them one by
  one under the group, each required or optional (the owner's request, 2026-12-04)."""
  name = _NAME.format(table="u")
  from groups import shown_name

  with connect() as connection:
    group_rows = connection.execute(
      f"""SELECT g.id, {shown_name("g")}, g.kind FROM member_groups g
      WHERE EXISTS (SELECT 1 FROM group_members m WHERE m.group_id = g.id AND m.user_id = %s)
      ORDER BY lower(g.name), g.id""",
      (viewer_id,),
    ).fetchall()
    member_rows = connection.execute(
      f"""SELECT m.group_id, u.id, {name} FROM group_members m JOIN users u ON u.id = m.user_id
      WHERE m.group_id = ANY(%s) AND m.user_id <> %s AND m.stopped_at IS NULL AND u.disabled_at IS NULL
      ORDER BY lower({name}), u.id""",
      ([row[0] for row in group_rows], viewer_id),
    ).fetchall() if group_rows else []
  members: dict[int, list[dict]] = {}
  for group_id, user_id, member_name in member_rows:
    members.setdefault(group_id, []).append({"id": user_id, "name": member_name})
  return [
    {
      "id": group_id, "name": group_name, "kind": group_kind,
      "member_count": len(members.get(group_id, [])), "members": members.get(group_id, []),
    }
    for group_id, group_name, group_kind in group_rows
  ]


def _invitees(connection, organizer_id: int, chosen_people, chosen_groups) -> dict[int, dict]:
  """{user id: {"required", "group_id"}} for the people and groups chosen, checked. A person chosen by name and also
  in a chosen group is invited once, as chosen by name."""
  invitees: dict[int, dict] = {}
  for group in chosen_groups or []:
    group_id = _whole_number((group or {}).get("id"))
    found = group_id is not None and connection.execute(
      "SELECT 1 FROM group_members WHERE group_id = %s AND user_id = %s", (group_id, organizer_id)
    ).fetchone()
    if not found:
      raise AppointmentProblem("You can only invite groups you are in.")
    rows = connection.execute(
      """SELECT m.user_id FROM group_members m JOIN users u ON u.id = m.user_id
      WHERE m.group_id = %s AND m.user_id <> %s AND m.stopped_at IS NULL AND u.disabled_at IS NULL""",
      (group_id, organizer_id),
    ).fetchall()
    # With "members" ([{id, required}]), only those members are invited, each as chosen (the form lists them one by
    # one); without it, everyone in the group, as the group's "required" says.
    group_default = bool((group or {}).get("required", True))
    chosen_members = (group or {}).get("members")
    if chosen_members is not None:
      choice = {
        _whole_number((member or {}).get("id")): bool((member or {}).get("required", group_default))
        for member in chosen_members if isinstance(member, dict)
      }
    else:
      choice = None
    for (user_id,) in rows:
      if choice is not None and user_id not in choice:
        continue
      required = choice[user_id] if choice is not None else group_default
      if user_id not in invitees:
        invitees[user_id] = {"required": required, "group_id": group_id}
      elif required:
        invitees[user_id]["required"] = True
  for person in chosen_people or []:
    user_id = _whole_number((person or {}).get("id"))
    if user_id is None or user_id == organizer_id:
      raise AppointmentProblem("Choose the people to invite from the list.")
    found = connection.execute(
      "SELECT 1 FROM users WHERE id = %s AND disabled_at IS NULL AND NULLIF(concat_ws(' ', first_name, last_name), '') IS NOT NULL",
      (user_id,),
    ).fetchone()
    if not found:
      raise AppointmentProblem("One of the people chosen can no longer be invited.")
    invitees[user_id] = {"required": bool((person or {}).get("required", True)), "group_id": None}
  if not invitees:
    raise AppointmentProblem("Choose someone to invite: a member, or a group with other members in it (and keep at least one of them).")
  if len(invitees) > MAX_INVITEES:
    raise AppointmentProblem(f"An appointment can invite at most {MAX_INVITEES} people.")
  return invitees


# --- making and listing ------------------------------------------------------------------------------------


def create(organizer_id: int, details: dict, now: datetime | None = None) -> int:
  """Makes the appointment and its invitations. Returns its id; send_invitations tells everyone (after answering)."""
  now = now or datetime.now(timezone.utc)
  title = _title(details.get("title"))
  starts_at, zone_name = _moment(details.get("date"), details.get("time"), details.get("timezone"), now)
  duration = _whole_number(details.get("duration_minutes"))
  if duration not in DURATIONS:
    raise AppointmentProblem("Choose how long it lasts.")
  reminder = details.get("reminder_minutes")
  reminder = None if reminder in (None, "", 0, "0") else _whole_number(reminder)
  if reminder is not None and reminder not in REMINDERS:
    raise AppointmentProblem("Choose when to send the reminder.")
  note = _note(details.get("note"))
  files = _checked_files(organizer_id, details.get("files"))
  with connect() as connection:
    coming = connection.execute(
      "SELECT count(*) FROM appointments WHERE organizer_id = %s AND cancelled_at IS NULL AND starts_at > %s",
      (organizer_id, now),
    ).fetchone()[0]
    if coming >= MAX_COMING:
      raise AppointmentProblem(f"You already have {coming} coming appointments, the most you can have at once.", 409)
    invitees = _invitees(connection, organizer_id, details.get("people"), details.get("groups"))
    blocked = _blocking_problem(_busy(connection, organizer_id, invitees, starts_at, zone_name, duration))
    if blocked:
      raise AppointmentProblem(blocked, 409)
    appointment_id = connection.execute(
      """INSERT INTO appointments (organizer_id, title, starts_at, timezone, duration_minutes, note_html, note_text,
      reminder_minutes, created_at, updated_at, organizer_token) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
      (organizer_id, title, starts_at, zone_name, duration, note["html"], note["text"], reminder, now, now, secrets.token_urlsafe(24)),
    ).fetchone()[0]
    for user_id, invitee in invitees.items():
      connection.execute(
        """INSERT INTO appointment_invitations (appointment_id, user_id, group_id, required, token)
        VALUES (%s, %s, %s, %s, %s)""",
        (appointment_id, user_id, invitee["group_id"], invitee["required"], secrets.token_urlsafe(24)),
      )
    if files:
      _keep_files(connection, appointment_id, files)
  return appointment_id


def _busy(connection, organizer_id: int, invitees: dict, starts_at: datetime, zone_name: str, duration: int,
          leave_out: int = 0) -> list[dict]:
  """Who, of the organizer and the invitees, already has something then: another appointment that overlaps (one they
  made, or were invited to and did not decline; cancelled ones do not count) or a scheduled task on that day (tasks
  have a date but no time, so the whole day counts). Each {"user_id", "name", "required", "reasons"}; the organizer
  is "You" and counts as required. Says nothing of what the other things are."""
  user_ids = [organizer_id, *invitees]
  ends_at = starts_at + timedelta(minutes=duration)
  local_day = starts_at.astimezone(ZoneInfo(zone_name)).date()
  with_appointment = {row[0] for row in connection.execute(
    """SELECT DISTINCT person.user_id FROM appointments a
    JOIN LATERAL (
      SELECT a.organizer_id AS user_id
      UNION ALL
      SELECT i.user_id FROM appointment_invitations i WHERE i.appointment_id = a.id AND i.status <> 'declined'
    ) person ON true
    WHERE a.cancelled_at IS NULL AND person.user_id = ANY(%s) AND a.id <> %s
      AND a.starts_at < %s AND a.starts_at + a.duration_minutes * interval '1 minute' > %s""",
    (user_ids, leave_out, ends_at, starts_at),
  ).fetchall()}
  with_task = {row[0] for row in connection.execute(
    "SELECT DISTINCT user_id FROM admin_scheduled_tasks WHERE user_id = ANY(%s) AND on_date = %s", (user_ids, local_day)
  ).fetchall()}
  names = dict(connection.execute(
    f"SELECT id, {_NAME.format(table='users')} FROM users WHERE id = ANY(%s)", (user_ids,)
  ).fetchall())
  busy = []
  for user_id in user_ids:
    reasons = []
    if user_id in with_appointment:
      reasons.append("has another appointment then")
    if user_id in with_task:
      reasons.append("has a scheduled task that day")
    if reasons:
      is_organizer = user_id == organizer_id
      busy.append({
        "user_id": user_id, "name": "You" if is_organizer else names.get(user_id, "A member"),
        "required": True if is_organizer else invitees[user_id]["required"], "reasons": reasons,
      })
  return busy


def _blocking_problem(busy: list[dict]) -> str:
  """The refusal when a required person (or the organizer) is busy; "" when none is."""
  required = [each for each in busy if each["required"]]
  if not required:
    return ""
  who = "; ".join(f"{each['name']} {' and '.join(each['reasons'])}" for each in required)
  return f"Choose another time: {who}. A required person must be free (make them optional to invite them anyway)."


def availability(organizer_id: int, details: dict, now: datetime | None = None) -> dict:
  """The check on the form as the time and the people are chosen (the owner's request, 2026-12-04): who is busy
  then (_busy). A required person (or the organizer) who is busy blocks the appointment (create refuses it); an
  optional one is only a warning. Answers {"busy": [{"name", "required", "reasons"}], "blocked", "problem"};
  problem is set (and busy empty) while the time or the people cannot be read yet."""
  now = now or datetime.now(timezone.utc)
  try:
    starts_at, zone_name = _moment(details.get("date"), details.get("time"), details.get("timezone"), now)
    duration = _whole_number(details.get("duration_minutes"))
    if duration not in DURATIONS:
      raise AppointmentProblem("Choose how long it lasts.")
    with connect() as connection:
      chosen = details.get("people") or details.get("groups")
      invitees = _invitees(connection, organizer_id, details.get("people"), details.get("groups")) if chosen else {}
      busy = _busy(connection, organizer_id, invitees, starts_at, zone_name, duration)
  except AppointmentProblem as problem:
    return {"busy": [], "blocked": "", "problem": str(problem)}
  return {
    "busy": [{key: each[key] for key in ("name", "required", "reasons")} for each in busy],
    "blocked": _blocking_problem(busy),
    "problem": "",
  }


_APPOINTMENT = f"""a.id, a.organizer_id, {_NAME.format(table='o')}, a.title, a.starts_at, a.timezone, a.duration_minutes,
  a.note_html, a.note_text, a.reminder_minutes, a.cancelled_at"""


def _appointment(row) -> dict:
  return {
    "id": row[0], "organizer_id": row[1], "organizer": row[2], "title": row[3],
    "starts_at": row[4].isoformat(), "timezone": row[5], "when": when_label(row[4], row[5]),
    "duration_minutes": row[6], "length": length_label(row[6]), "note_html": row[7], "note_text": row[8],
    "reminder_minutes": row[9], "reminder": reminder_label(row[9]), "cancelled": row[10] is not None,
    "_starts_at": row[4],
  }


def _invitations(connection, appointment_id: int, with_delivery: bool) -> list[dict]:
  rows = connection.execute(
    f"""SELECT i.id, i.user_id, {_NAME.format(table='u')}, i.required, i.status, i.notice_result, g.name, u.disabled_at IS NOT NULL
    FROM appointment_invitations i JOIN users u ON u.id = i.user_id LEFT JOIN member_groups g ON g.id = i.group_id
    WHERE i.appointment_id = %s ORDER BY NOT i.required, lower({_NAME.format(table='u')}), i.id""",
    (appointment_id,),
  ).fetchall()
  return [
    {"id": row[0], "user_id": row[1], "name": row[2], "required": row[3], "status": row[4],
     **({"notice": row[5]} if with_delivery else {}), "group": row[6], "closed": row[7]}
    for row in rows
  ]


def _proposals(connection, appointment_id: int, status: str = "waiting") -> list[dict]:
  rows = connection.execute(
    f"""SELECT p.id, p.invitation_id, {_NAME.format(table='u')}, p.starts_at, p.timezone, p.message, p.status
    FROM appointment_proposals p JOIN appointment_invitations i ON i.id = p.invitation_id JOIN users u ON u.id = i.user_id
    WHERE p.appointment_id = %s AND p.status = %s ORDER BY p.created_at, p.id""",
    (appointment_id, status),
  ).fetchall()
  return [
    {"id": row[0], "invitation_id": row[1], "by": row[2], "starts_at": row[3].isoformat(), "timezone": row[4],
     "when": when_label(row[3], row[4]), "message": row[5], "status": row[6]}
    for row in rows
  ]


def overview(user_id: int, now: datetime | None = None) -> dict:
  """The member's appointments: those they organized and those they were invited to, coming ones soonest first,
  then the past PAST_DAYS days. Names only, never addresses."""
  now = now or datetime.now(timezone.utc)
  since = now - timedelta(days=PAST_DAYS)
  with connect() as connection:
    organized_rows = connection.execute(
      f"""SELECT {_APPOINTMENT} FROM appointments a JOIN users o ON o.id = a.organizer_id
      WHERE a.organizer_id = %s AND a.starts_at >= %s ORDER BY a.starts_at, a.id""",
      (user_id, since),
    ).fetchall()
    organized = []
    for row in organized_rows:
      appointment = _appointment(row)
      appointment["invitations"] = _invitations(connection, appointment["id"], with_delivery=True)
      appointment["files"] = _public_files(_files(connection, appointment["id"]))
      appointment["proposals"] = _proposals(connection, appointment["id"])
      organized.append(appointment)
    invited_rows = connection.execute(
      f"""SELECT {_APPOINTMENT}, i.id, i.required, i.status FROM appointment_invitations i
      JOIN appointments a ON a.id = i.appointment_id JOIN users o ON o.id = a.organizer_id
      WHERE i.user_id = %s AND a.starts_at >= %s ORDER BY a.starts_at, a.id""",
      (user_id, since),
    ).fetchall()
    invited = []
    for row in invited_rows:
      appointment = _appointment(row[:11])
      appointment["my_invitation"] = {"id": row[11], "required": row[12], "status": row[13]}
      appointment["files"] = _public_files(_files(connection, appointment["id"]))
      appointment["invitations"] = [
        each for each in _invitations(connection, appointment["id"], with_delivery=False) if not each["closed"]
      ]
      appointment["my_proposals"] = [
        each for each in _proposals(connection, appointment["id"]) if each["invitation_id"] == row[11]
      ]
      invited.append(appointment)
  for appointment in organized + invited:
    appointment["calendar"] = calendar_links(appointment)
    appointment["is_past"] = appointment.pop("_starts_at") <= now
  return {
    "organized": [each for each in organized if not each["is_past"]],
    "invited": [each for each in invited if not each["is_past"]],
    "past": sorted(
      [each for each in organized + invited if each["is_past"]], key=lambda each: each["starts_at"], reverse=True
    ),
  }


def cancel(organizer_id: int, appointment_id: int, now: datetime | None = None) -> None:
  """The organizer cancels one of their coming appointments. tell_cancelled tells everyone (after answering)."""
  now = now or datetime.now(timezone.utc)
  with connect() as connection:
    changed = connection.execute(
      """UPDATE appointments SET cancelled_at = %s, updated_at = %s
      WHERE id = %s AND organizer_id = %s AND cancelled_at IS NULL AND starts_at > %s""",
      (now, now, appointment_id, organizer_id, now),
    ).rowcount
    if not changed:
      raise AppointmentProblem("That appointment was not found among your coming ones.", 404)
    connection.execute(
      "UPDATE appointment_proposals SET status = 'declined', answered_at = %s WHERE appointment_id = %s AND status = 'waiting'",
      (now, appointment_id),
    )


def change_time(organizer_id: int, appointment_id: int, details: dict, now: datetime | None = None) -> None:
  """The organizer moves one of their coming appointments to a new date and time (the owner's request, 2026-12-04).
  The note may be changed with it (details["note"], {"html"}; left out keeps it). The title, attachments and people
  stay; everyone is asked again (statuses back to waiting, a "New time"
  invitation from send_invitations after answering), waiting proposals are set aside, and the reminder goes again.
  A busy required person (or the organizer) blocks it, as when it was made (this appointment itself not counted)."""
  now = now or datetime.now(timezone.utc)
  starts_at, zone_name = _moment(details.get("date"), details.get("time"), details.get("timezone"), now)
  note = _note(details["note"]) if details.get("note") is not None else None
  with connect() as connection:
    row = connection.execute(
      """SELECT starts_at, timezone, duration_minutes FROM appointments
      WHERE id = %s AND organizer_id = %s AND cancelled_at IS NULL AND starts_at > %s""",
      (appointment_id, organizer_id, now),
    ).fetchone()
    if row is None:
      raise AppointmentProblem("That appointment was not found among your coming ones.", 404)
    if row[0] == starts_at and row[1] == zone_name:
      raise AppointmentProblem("That is the time it has already. Choose a new date or time.")
    invitees = {
      user_id: {"required": required}
      for user_id, required in connection.execute(
        "SELECT user_id, required FROM appointment_invitations WHERE appointment_id = %s", (appointment_id,)
      ).fetchall()
    }
    blocked = _blocking_problem(_busy(connection, organizer_id, invitees, starts_at, zone_name, row[2], leave_out=appointment_id))
    if blocked:
      raise AppointmentProblem(blocked, 409)
    connection.execute(
      "UPDATE appointments SET starts_at = %s, timezone = %s, reminder_sent_at = NULL, updated_at = %s WHERE id = %s",
      (starts_at, zone_name, now, appointment_id),
    )
    if note is not None:
      connection.execute(
        "UPDATE appointments SET note_html = %s, note_text = %s WHERE id = %s", (note["html"], note["text"], appointment_id)
      )
    connection.execute(
      "UPDATE appointment_proposals SET status = 'replaced', answered_at = %s WHERE appointment_id = %s AND status = 'waiting'",
      (now, appointment_id),
    )
    connection.execute(
      """UPDATE appointment_invitations SET status = 'waiting', answered_at = NULL, notified_at = NULL, notice_result = ''
      WHERE appointment_id = %s""",
      (appointment_id,),
    )


# --- answers -----------------------------------------------------------------------------------------------


def _open_invitation(connection, where: str, value, now: datetime):
  """The invitation (by its id or token) with its appointment, or AppointmentProblem when it cannot be answered."""
  row = connection.execute(
    f"""SELECT i.id, i.user_id, i.status, a.id, a.cancelled_at, a.starts_at, u.disabled_at
    FROM appointment_invitations i JOIN appointments a ON a.id = i.appointment_id JOIN users u ON u.id = i.user_id
    WHERE {where}""",
    (value,),
  ).fetchone()
  if row is None or row[6] is not None:
    raise AppointmentProblem("This invitation was not found. The link may be old, or the account was closed.", 404)
  if row[4] is not None:
    raise AppointmentProblem("This appointment was cancelled.", 409)
  if row[5] <= now:
    raise AppointmentProblem("This appointment has already happened.", 409)
  return row


def _answer(connection, invitation_row, confirm: bool, now: datetime) -> dict:
  status = "confirmed" if confirm else "declined"
  changed = invitation_row[2] != status
  if changed:
    connection.execute(
      "UPDATE appointment_invitations SET status = %s, answered_at = %s, answered_by = NULL WHERE id = %s", (status, now, invitation_row[0])
    )
  return {"invitation_id": invitation_row[0], "status": status, "changed": changed}


def answer(user_id: int, invitation_id: int, confirm: bool, now: datetime | None = None) -> dict:
  """The member confirms or declines one of their invitations on the page. Answers {"invitation_id", "status",
  "changed"}; when changed, tell_organizer tells the organizer (after answering)."""
  now = now or datetime.now(timezone.utc)
  with connect() as connection:
    row = _open_invitation(connection, "i.id = %s", invitation_id, now)
    if row[1] != user_id:
      raise AppointmentProblem("That invitation was not found.", 404)
    return _answer(connection, row, confirm, now)


def invitation_by_token(token: str) -> dict:
  """What a link in an invitation is about, for the small answer page: the appointment, who it is from and the
  invitee's answer. Raises AppointmentProblem for a link that is no good."""
  with connect() as connection:
    row = connection.execute(
      f"""SELECT {_APPOINTMENT}, i.id, i.required, i.status, COALESCE(u.first_name, ''), u.disabled_at
      FROM appointment_invitations i JOIN appointments a ON a.id = i.appointment_id
      JOIN users o ON o.id = a.organizer_id JOIN users u ON u.id = i.user_id
      WHERE i.token = %s""",
      (token or "",),
    ).fetchone()
  if row is None:
    # The organizer's copy: the same page, for nobody's invitation.
    with connect() as connection:
      found = connection.execute(
        f"""SELECT {_APPOINTMENT}, 0, true, 'waiting', COALESCE(o.first_name, ''), o.disabled_at
        FROM appointments a JOIN users o ON o.id = a.organizer_id WHERE a.organizer_token = %s""",
        (token or "",),
      ).fetchone()
    if found is not None:
      row = found
  if row is None or row[15] is not None:
    raise AppointmentProblem("This link is not valid. It may be old, or the account was closed.", 404)
  appointment = _appointment(row[:11])
  appointment.update({"invitation_id": row[11], "required": row[12], "status": row[13], "first_name": row[14],
                      "is_organizer_copy": row[11] == 0})
  with connect() as connection:
    appointment["files"] = _public_files(_files(connection, appointment["id"]))
  return appointment


def organizer_copy_page(token: str) -> str:
  """What a button on the organizer's copy does: nothing, and says so."""
  invitation = invitation_by_token(token)
  return _page(
    "This is your copy",
    "<p class=done>This is your copy of the invitation, so nothing was answered or changed.</p>"
    "<p>The people you invited answer with the same buttons in their own emails. You are told as each one answers.</p>"
    f"<div class=details><p><strong>{escape(invitation['title'])}</strong><br>{escape(invitation['when'])}</p></div>"
    f"<p><a href=\"{escape(page_address())}\">See their answers on the Appointments page</a></p>",
  )


def answer_by_token(token: str, confirm: bool, now: datetime | None = None) -> dict:
  now = now or datetime.now(timezone.utc)
  with connect() as connection:
    row = _open_invitation(connection, "i.token = %s", token or "", now)
    return _answer(connection, row, confirm, now)


def _propose(connection, row, details: dict, now: datetime) -> int:
  """Saves a proposal for an open invitation (row from _open_invitation), replacing the invitee's earlier waiting one.
  At most PROPOSALS_PER_DAY a day for one invitation, so a forwarded link cannot flood the organizer."""
  starts_at, zone_name = _moment(details.get("date"), details.get("time"), details.get("timezone"), now)
  message = " ".join(str(details.get("message") or "").split())
  if len(message) > MESSAGE_LIMIT:
    raise AppointmentProblem(f"The message can be at most {MESSAGE_LIMIT} characters.")
  invitation_id = row[0]
  recent = connection.execute(
    "SELECT count(*) FROM appointment_proposals WHERE invitation_id = %s AND created_at > %s",
    (invitation_id, now - timedelta(days=1)),
  ).fetchone()[0]
  if recent >= PROPOSALS_PER_DAY:
    raise AppointmentProblem(f"You have proposed {recent} times today, the most for one day. Please try again tomorrow.", 409)
  connection.execute(
    "UPDATE appointment_proposals SET status = 'replaced', answered_at = %s WHERE invitation_id = %s AND status = 'waiting'",
    (now, invitation_id),
  )
  return connection.execute(
    """INSERT INTO appointment_proposals (appointment_id, invitation_id, starts_at, timezone, message, token, created_at)
    VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id""",
    (row[3], invitation_id, starts_at, zone_name, message, secrets.token_urlsafe(24), now),
  ).fetchone()[0]


def propose(user_id: int, invitation_id: int, details: dict, now: datetime | None = None) -> int:
  """An invitee proposes another time on the page (Reschedule). Returns the proposal's id; tell_proposal tells the
  organizer (after answering)."""
  now = now or datetime.now(timezone.utc)
  with connect() as connection:
    row = _open_invitation(connection, "i.id = %s", invitation_id, now)
    if row[1] != user_id:
      raise AppointmentProblem("That invitation was not found.", 404)
    return _propose(connection, row, details, now)


def propose_by_token(token: str, details: dict, now: datetime | None = None) -> int:
  """The same through the invitation's link, with no login (the owner's request, 2026-12-04). The link's token
  stands for that one invitation only: it can answer it or propose a time for it, nothing else, and stops working
  once the appointment is cancelled or past or the account is closed. The organizer still decides."""
  now = now or datetime.now(timezone.utc)
  with connect() as connection:
    row = _open_invitation(connection, "i.token = %s", token or "", now)
    return _propose(connection, row, details, now)


def _open_proposal(connection, where: str, value, now: datetime):
  row = connection.execute(
    f"""SELECT p.id, p.appointment_id, p.invitation_id, p.starts_at, p.timezone, p.status, a.organizer_id,
      a.cancelled_at, o.disabled_at
    FROM appointment_proposals p JOIN appointments a ON a.id = p.appointment_id JOIN users o ON o.id = a.organizer_id
    WHERE {where}""",
    (value,),
  ).fetchone()
  if row is None or row[8] is not None:
    raise AppointmentProblem("This proposal was not found. The link may be old, or the account was closed.", 404)
  if row[7] is not None:
    raise AppointmentProblem("This appointment was cancelled.", 409)
  if row[5] != "waiting":
    raise AppointmentProblem(
      "This proposal was answered already." if row[5] in ("accepted", "declined") else "A newer time was proposed since.", 409
    )
  if row[3] <= now:
    raise AppointmentProblem("The time proposed has already passed.", 409)
  return row


def _answer_proposal(connection, row, accept: bool, now: datetime) -> dict:
  proposal_id, appointment_id, invitation_id, starts_at, zone_name = row[:5]
  connection.execute(
    "UPDATE appointment_proposals SET status = %s, answered_at = %s WHERE id = %s",
    ("accepted" if accept else "declined", now, proposal_id),
  )
  if accept:
    connection.execute(
      """UPDATE appointments SET starts_at = %s, timezone = %s, reminder_sent_at = NULL, updated_at = %s WHERE id = %s""",
      (starts_at, zone_name, now, appointment_id),
    )
    connection.execute(
      "UPDATE appointment_proposals SET status = 'replaced', answered_at = %s WHERE appointment_id = %s AND status = 'waiting'",
      (now, appointment_id),
    )
    # Everyone is asked about the new time; the one who proposed it has said yes already.
    connection.execute(
      """UPDATE appointment_invitations SET status = CASE WHEN id = %s THEN 'confirmed' ELSE 'waiting' END,
      answered_at = CASE WHEN id = %s THEN %s ELSE NULL END, notified_at = NULL, notice_result = ''
      WHERE appointment_id = %s""",
      (invitation_id, invitation_id, now, appointment_id),
    )
  return {"proposal_id": proposal_id, "appointment_id": appointment_id, "accepted": accept}


def answer_proposal(organizer_id: int, proposal_id: int, accept: bool, now: datetime | None = None) -> dict:
  """The organizer accepts or declines a proposed time on the page. tell_proposal_answer tells everyone."""
  now = now or datetime.now(timezone.utc)
  with connect() as connection:
    row = _open_proposal(connection, "p.id = %s", proposal_id, now)
    if row[6] != organizer_id:
      raise AppointmentProblem("That proposal was not found.", 404)
    return _answer_proposal(connection, row, accept, now)


def proposal_by_token(token: str) -> dict:
  with connect() as connection:
    row = connection.execute(
      f"""SELECT {_APPOINTMENT}, p.id, p.starts_at, p.timezone, p.message, p.status, {_NAME.format(table='u')}, o.disabled_at
      FROM appointment_proposals p JOIN appointments a ON a.id = p.appointment_id JOIN users o ON o.id = a.organizer_id
      JOIN appointment_invitations i ON i.id = p.invitation_id JOIN users u ON u.id = i.user_id
      WHERE p.token = %s""",
      (token or "",),
    ).fetchone()
  if row is None or row[17] is not None:
    raise AppointmentProblem("This link is not valid. It may be old, or the account was closed.", 404)
  appointment = _appointment(row[:11])
  appointment.update({
    "proposal_id": row[11], "proposed_when": when_label(row[12], row[13]), "message": row[14], "status": row[15], "by": row[16],
  })
  return appointment


def answer_proposal_by_token(token: str, accept: bool, now: datetime | None = None) -> dict:
  now = now or datetime.now(timezone.utc)
  with connect() as connection:
    row = _open_proposal(connection, "p.token = %s", token or "", now)
    return _answer_proposal(connection, row, accept, now)


# --- telling people ----------------------------------------------------------------------------------------


def _deliver(user_id: int, subject: str, lines: list[str], words: str, link: str, attachments: list[dict] | None = None) -> dict:
  """An email (to a confirmed address of an open account) or a text, or both, as the member chose (sms.deliver).
  Raises when nothing reached them."""

  def send_the_email():
    with connect() as connection:
      row = connection.execute(
        """SELECT email FROM users WHERE id = %s AND email IS NOT NULL AND email_verified_at IS NOT NULL
        AND disabled_at IS NULL""",
        (user_id,),
      ).fetchone()
    if row is None:
      raise MailUnavailable("The member's address is not confirmed.")
    settings = load_mail_settings()
    email = EmailMessage()
    email["Subject"] = subject
    email["From"] = settings["from_address"]
    email["To"] = pii.decrypt(row[0])
    email.set_content("\n".join([*lines, "", "--", f"Sent by {_site_title()}: {sms.site_address('/')}"]) + "\n")
    # The appointment's files, each as itself (the invitations; a text cannot carry them, so its link page lists them).
    for attachment in attachments or []:
      main_type, _, sub_type = attachment["media_type"].partition("/")
      if "text" in attachment:
        # A calendar file (text/calendar; method=PUBLISH).
        email.add_attachment(attachment["text"], subtype=sub_type, filename=attachment["name"], params={"method": "PUBLISH"})
      else:
        email.add_attachment(attachment["path"].read_bytes(), maintype=main_type, subtype=sub_type, filename=attachment["name"])
    send_email(settings, email)

  return sms.deliver(user_id, send_the_email, words, link)


def _how(sent: dict) -> str:
  ways = [way for way in ("email", "text") if sent.get(way)]
  return "Told by " + " and ".join(ways) + "." if ways else "Not told: they get nothing from the site."


def _details_lines(appointment: dict) -> list[str]:
  lines = [f"When: {appointment['when']}", f"How long: {appointment['length']}"]
  if appointment["note_text"]:
    lines += ["", appointment["note_text"].strip()]
  if appointment.get("files"):
    lines += ["", "Attached: " + ", ".join(each["name"] for each in appointment["files"])]
  return lines


def _load(connection, appointment_id: int) -> dict | None:
  row = connection.execute(
    f"SELECT {_APPOINTMENT} FROM appointments a JOIN users o ON o.id = a.organizer_id WHERE a.id = %s", (appointment_id,)
  ).fetchone()
  if row is None:
    return None
  appointment = _appointment(row)
  appointment["files"] = _files(connection, appointment_id)
  appointment["_updated_at"], appointment["_organizer_token"] = connection.execute(
    "SELECT updated_at, organizer_token FROM appointments WHERE id = %s", (appointment_id,)
  ).fetchone()
  return appointment


# --- adding it to a calendar (the owner's request, 2026-12-04) ----------------------------------------------
# Directly where a calendar takes a link (Google Calendar, Outlook.com: they open with the event filled in, so the
# title, time and "with <organizer>" go to Google or Microsoft only when the member clicks); otherwise a calendar file
# (iCalendar, .ics; Apple Calendar, desktop Outlook and the rest): attached to the emails, and downloaded from the
# link page (no login) and the Appointments page. One UID per appointment and a SEQUENCE that grows with each change,
# so a new time or a cancellation updates the same event when its file is opened.


def _ics_text(value: str) -> str:
  return value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r\n", "\\n").replace("\n", "\\n")


def _fold(line: str) -> str:
  """An iCalendar line folded at 75 octets (RFC 5545)."""
  data = line.encode("utf-8")
  if len(data) <= 75:
    return line
  pieces, current = [], b""
  for character in line:
    encoded = character.encode("utf-8")
    if len(current) + len(encoded) > (75 if not pieces else 74):
      pieces.append(current.decode("utf-8"))
      current = b""
    current += encoded
  pieces.append(current.decode("utf-8"))
  return "\r\n ".join(pieces)


def _utc(moment: datetime) -> str:
  return moment.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def calendar_file(appointment: dict, cancelled: bool | None = None) -> str:
  """The appointment as an iCalendar file (one event; STATUS:CANCELLED once it is cancelled)."""
  starts_at = appointment["_starts_at"]
  ends_at = starts_at + timedelta(minutes=appointment["duration_minutes"])
  host = urlsplit(sms.site_address("/")).hostname or "localhost"
  updated = appointment.get("_updated_at") or datetime.now(timezone.utc)
  cancelled = appointment["cancelled"] if cancelled is None else cancelled
  description = f"With {appointment['organizer']}."
  if appointment.get("note_text"):
    description += "\n\n" + appointment["note_text"].strip()
  description += f"\n\n{page_address()}"
  lines = [
    "BEGIN:VCALENDAR", "VERSION:2.0", f"PRODID:-//{_ics_text(_site_title())}//Appointments//EN", "CALSCALE:GREGORIAN",
    "METHOD:PUBLISH", "BEGIN:VEVENT",
    f"UID:appointment-{appointment['id']}@{host}",
    f"DTSTAMP:{_utc(datetime.now(timezone.utc))}",
    f"SEQUENCE:{int(updated.timestamp())}",
    f"DTSTART:{_utc(starts_at)}", f"DTEND:{_utc(ends_at)}",
    f"SUMMARY:{_ics_text(appointment['title'])}",
    f"DESCRIPTION:{_ics_text(description)}",
    f"URL:{page_address()}",
    f"STATUS:{'CANCELLED' if cancelled else 'CONFIRMED'}",
    "END:VEVENT", "END:VCALENDAR",
  ]
  return "\r\n".join(_fold(line) for line in lines) + "\r\n"


def calendar_links(appointment: dict) -> dict:
  """Links that open Google Calendar and Outlook.com with the event filled in (title, time, who it is with)."""
  starts_at = appointment["_starts_at"]
  ends_at = starts_at + timedelta(minutes=appointment["duration_minutes"])
  details = f"With {appointment['organizer']}. {page_address()}"
  google = "https://calendar.google.com/calendar/render?" + urlencode({
    "action": "TEMPLATE", "text": appointment["title"], "dates": f"{_utc(starts_at)}/{_utc(ends_at)}", "details": details,
  })
  outlook = "https://outlook.live.com/calendar/0/deeplink/compose?" + urlencode({
    "path": "/calendar/action/compose", "rru": "addevent", "subject": appointment["title"],
    "startdt": starts_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    "enddt": ends_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "body": details,
  })
  return {"google": google, "outlook": outlook}


def _calendar_attachment(appointment: dict, cancelled: bool | None = None) -> dict:
  return {"text": calendar_file(appointment, cancelled), "name": "appointment.ics", "media_type": "text/calendar"}


def _calendar_lines(appointment: dict) -> list[str]:
  links = calendar_links(appointment)
  return [
    "Add it to your calendar:",
    f"Google Calendar: {links['google']}",
    f"Outlook.com: {links['outlook']}",
    "Apple Calendar, Outlook and others: open the attached appointment.ics.",
  ]


def calendar_for_member(user_id: int, appointment_id: int) -> dict:
  """The calendar file for the organizer or someone invited (the page). Answers {"text", "name"}."""
  with connect() as connection:
    allowed = connection.execute(
      """SELECT 1 FROM appointments a WHERE a.id = %s AND (a.organizer_id = %s OR EXISTS (
        SELECT 1 FROM appointment_invitations i WHERE i.appointment_id = a.id AND i.user_id = %s))""",
      (appointment_id, user_id, user_id),
    ).fetchone()
    appointment = _load(connection, appointment_id) if allowed else None
  if appointment is None:
    raise AppointmentProblem("That appointment was not found.", 404)
  return {"text": calendar_file(appointment), "name": "appointment.ics"}


def calendar_by_token(token: str) -> dict:
  """The calendar file through an invitation's link (no login; that invitation's appointment only)."""
  with connect() as connection:
    appointment_id = _appointment_of_token(connection, token)
    appointment = _load(connection, appointment_id) if appointment_id else None
  if appointment is None:
    raise AppointmentProblem("This link is not valid. It may be old, or the account was closed.", 404)
  return {"text": calendar_file(appointment), "name": "appointment.ics"}


def send_invitations(appointment_id: int, again: bool = False) -> dict:
  """Tells each invitee not told yet (notified_at, claimed before sending, so each goes once). again: the time
  moved (a proposal was accepted) and they are asked about the new time. Then the organizer gets one copy (the
  owner's request, 2026-12-04): the same details, who it went to and how each was told, with no answer links.
  Returns how many went and failed."""
  result = {"sent": 0, "failed": 0}
  with connect() as connection:
    appointment = _load(connection, appointment_id)
    if appointment is None or appointment["cancelled"]:
      return result
    rows = connection.execute(
      """UPDATE appointment_invitations SET notified_at = now(), notice_result = 'Sending'
      WHERE appointment_id = %s AND notified_at IS NULL AND status = 'waiting' RETURNING id, user_id, token, required""",
      (appointment_id,),
    ).fetchall()
    names = dict(connection.execute(
      f"SELECT id, {_NAME.format(table='users')} FROM users WHERE id = ANY(%s)", ([row[1] for row in rows],)
    ).fetchall()) if rows else {}
  told = []
  attachments = [
    {"path": _file_path(appointment_id, each), "name": each["name"], "media_type": each["media_type"]}
    for each in appointment["files"] if _file_path(appointment_id, each).is_file()
  ] + [_calendar_attachment(appointment)]
  for index, (invitation_id, user_id, token, required) in enumerate(rows):
    if index:
      time.sleep(PAUSE_SECONDS)
    answer_link = api_address(f"/appointment-answer?token={token}")
    kind = "required" if required else "optional"
    subject, opening, lines = _invitation_text(appointment, again, f"You are {kind}.", [
      f"Confirm: {answer_link}&answer=confirm",
      f"Decline: {answer_link}&answer=decline",
      f"Propose another time: {answer_link}&answer=reschedule",
    ])
    words = f"{opening} {appointment['when']}." + (" Files are attached." if appointment["files"] else "") + " Confirm, decline or propose another time:"
    try:
      sent = _deliver(user_id, subject, lines, words, answer_link, attachments)
      outcome = _how(sent)
      result["sent"] += 1
    except Exception as problem:
      outcome = "Not told: " + (str(problem) if isinstance(problem, MailUnavailable) else "it could not be sent.")
      logger.error("Appointment %s invitation %s not sent: %s", appointment_id, invitation_id, type(problem).__name__)
      result["failed"] += 1
    with connect() as connection:
      connection.execute("UPDATE appointment_invitations SET notice_result = %s WHERE id = %s", (outcome[:200], invitation_id))
    told.append(f"- {names.get(user_id, 'A member')} ({kind}): {outcome}")
  if told:
    _copy_organizer(appointment, told, again, attachments)
  return result


def _invitation_text(appointment: dict, again: bool, kind_line: str, answer_lines: list[str]) -> tuple[str, str, list[str]]:
  """An invitation's subject, opening and lines (the invitees' and, with stand-in answer lines, the organizer's copy,
  so the two read alike)."""
  if again:
    subject = f"New time: {appointment['title']}"
    opening = f"{appointment['organizer']} moved “{appointment['title']}” to a new time. Can you come?"
  else:
    subject = f"{appointment['organizer']} invited you: {appointment['title']}"
    opening = f"{appointment['organizer']} invited you to “{appointment['title']}” on {_site_title()}."
  lines = [opening, "", *_details_lines(appointment), kind_line, "", *answer_lines, "", *_calendar_lines(appointment)]
  return subject, opening, lines


def _copy_organizer(appointment: dict, told: list[str], again: bool, attachments: list[dict]) -> bool:
  """The organizer's copy of the invitations just sent (the owner's request, 2026-12-04: "I want to see exactly what
  they see"): the same email, subject and attachments (the appointment's files and the calendar file), with real
  links that open the same pages, through the organizer's own code (organizer_token), so a button there answers for
  nobody (organizer_copy_page). Below it, who it went to and how each was told."""
  token = appointment.get("_organizer_token") or ""
  answer_link = api_address(f"/appointment-answer?token={token}")
  everyone_optional = all("(optional)" in line for line in told)
  subject, opening, lines = _invitation_text(appointment, again, f"You are {'optional' if everyone_optional else 'required'}.", [
    f"Confirm: {answer_link}&answer=confirm",
    f"Decline: {answer_link}&answer=decline",
    f"Propose another time: {answer_link}&answer=reschedule",
  ])
  count = len(told)
  people = "1 person" if count == 1 else f"{count} people"
  link = page_address()
  lines = [
    *lines, "", "-----", f"This is your copy, as it went to {people}. Its links show you what they see but answer for nobody.",
    "", "Who it went to:", *told, "", f"You will be told as each person answers. See their answers on the Appointments page: {link}",
  ]
  return _tell(appointment["organizer_id"], subject, lines, f"Your copy: {opening} {appointment['when']}.", answer_link,
               "organizer's copy", attachments)


def _tell(user_id: int, subject: str, lines: list[str], words: str, link: str, what: str, attachments: list[dict] | None = None) -> bool:
  try:
    _deliver(user_id, subject, lines, words, link, attachments)
    return True
  except Exception as problem:
    logger.error("Appointment notice (%s) not sent: %s", what, type(problem).__name__)
    return False


def tell_organizer(invitation_id: int) -> bool:
  """Tells the organizer how an invitee answered (after the answer), and who set it when an administrator did."""
  with connect() as connection:
    row = connection.execute(
      f"SELECT i.appointment_id, i.status, i.required, {_NAME.format(table='u')}, i.answered_by FROM appointment_invitations i JOIN users u ON u.id = i.user_id WHERE i.id = %s",
      (invitation_id,),
    ).fetchone()
    if row is None:
      return False
    appointment = _load(connection, row[0])
  if appointment is None or appointment["cancelled"]:
    return False
  done = "will come to" if row[1] == "confirmed" else "cannot come to"
  kind = "required" if row[2] else "optional"
  words = f"{row[3]} ({kind}) {done} “{appointment['title']}” on {appointment['when']}."
  if row[4]:
    words += f" (Recorded for them by {row[4]}, one of the site's administrators.)"
  link = page_address()
  return _tell(appointment["organizer_id"], f"{row[3]} {'confirmed' if row[1] == 'confirmed' else 'declined'}: {appointment['title']}",
               [words, "", f"See everyone's answers: {link}"], words, link, "answer")


def tell_proposal(proposal_id: int) -> bool:
  """Tells the organizer an invitee proposed another time, with Accept and Decline links (no login needed)."""
  with connect() as connection:
    row = connection.execute(
      f"""SELECT p.appointment_id, p.token, p.starts_at, p.timezone, p.message, {_NAME.format(table='u')}
      FROM appointment_proposals p JOIN appointment_invitations i ON i.id = p.invitation_id JOIN users u ON u.id = i.user_id
      WHERE p.id = %s AND p.status = 'waiting'""",
      (proposal_id,),
    ).fetchone()
    if row is None:
      return False
    appointment = _load(connection, row[0])
  if appointment is None or appointment["cancelled"]:
    return False
  link = api_address(f"/appointment-proposal?token={row[1]}")
  new_time = when_label(row[2], row[3])
  words = f"{row[5]} asks to move “{appointment['title']}” from {appointment['when']} to {new_time}."
  lines = [words]
  if row[4]:
    lines += ["", f"Their message: {row[4]}"]
  lines += [
    "", "If you accept, the appointment moves and everyone is asked to confirm the new time.",
    f"Accept: {link}&answer=accept", f"Decline: {link}&answer=decline",
    f"Or answer on the Appointments page: {page_address()}",
  ]
  return _tell(appointment["organizer_id"], f"New time proposed: {appointment['title']}", lines, words + " Accept or decline:", link, "proposal")


def tell_proposal_answer(proposal_id: int) -> dict:
  """After the organizer answers a proposal: the one who proposed it is told, and when accepted everyone else is
  asked about the new time."""
  with connect() as connection:
    row = connection.execute(
      "SELECT p.appointment_id, p.status, i.user_id FROM appointment_proposals p JOIN appointment_invitations i ON i.id = p.invitation_id WHERE p.id = %s",
      (proposal_id,),
    ).fetchone()
    if row is None:
      return {"sent": 0, "failed": 0}
    appointment = _load(connection, row[0])
  if appointment is None:
    return {"sent": 0, "failed": 0}
  link = page_address()
  if row[1] == "accepted":
    words = f"{appointment['organizer']} accepted your new time: “{appointment['title']}” is now {appointment['when']}."
  else:
    words = f"{appointment['organizer']} kept the time of “{appointment['title']}”: {appointment['when']}."
  accepted = row[1] == "accepted"
  _tell(row[2], f"{'New time accepted' if accepted else 'Time kept'}: {appointment['title']}",
        [words, "", link, *(["", *_calendar_lines(appointment)] if accepted else [])], words, link, "proposal answer",
        [_calendar_attachment(appointment)] if accepted else None)
  return send_invitations(row[0], again=True) if row[1] == "accepted" else {"sent": 0, "failed": 0}


def tell_cancelled(appointment_id: int) -> int:
  """Tells everyone invited who had not declined that the appointment was cancelled. Returns how many were told."""
  with connect() as connection:
    appointment = _load(connection, appointment_id)
    rows = connection.execute(
      "SELECT user_id FROM appointment_invitations WHERE appointment_id = %s AND status <> 'declined'", (appointment_id,)
    ).fetchall()
  if appointment is None:
    return 0
  words = f"{appointment['organizer']} cancelled “{appointment['title']}” on {appointment['when']}."
  told = 0
  for index, (user_id,) in enumerate(rows):
    if index:
      time.sleep(PAUSE_SECONDS)
    told += _tell(user_id, f"Cancelled: {appointment['title']}",
                  [words, "", "If you added it to your calendar, open the attached appointment.ics to mark it cancelled there, or delete it."],
                  words, "", "cancel", [_calendar_attachment(appointment, cancelled=True)])
  return told


def send_due(now: datetime | None = None) -> dict:
  """Sends each reminder that is due (run every five minutes with the other emails): to the organizer and everyone
  who has not declined. Claimed before sending, so it goes once. A reminder whose moment was before the appointment
  was made or moved is not sent (they were just told)."""
  now = now or datetime.now(timezone.utc)
  result = {"sent": 0, "failed": 0, "skipped": 0, "already_running": False}
  try:
    remove_old_files(now)
  except Exception:
    logger.exception("Old appointment files were not removed.")
  with connect() as lock_connection:
    if not lock_connection.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_NUMBER,)).fetchone()[0]:
      result["already_running"] = True
      return result
    try:
      with connect() as connection:
        rows = connection.execute(
          """SELECT id, starts_at - reminder_minutes * interval '1 minute' < updated_at FROM appointments
          WHERE reminder_minutes IS NOT NULL AND reminder_sent_at IS NULL AND cancelled_at IS NULL
            AND starts_at > %s AND starts_at - reminder_minutes * interval '1 minute' <= %s""",
          (now, now),
        ).fetchall()
      for appointment_id, too_late in rows:
        with connect() as connection:
          claimed = connection.execute(
            "UPDATE appointments SET reminder_sent_at = %s WHERE id = %s AND reminder_sent_at IS NULL RETURNING id",
            (now, appointment_id),
          ).fetchone()
          if claimed is None:
            continue
          if too_late:
            result["skipped"] += 1
            continue
          appointment = _load(connection, appointment_id)
          rows_people = connection.execute(
            "SELECT user_id, token, status FROM appointment_invitations WHERE appointment_id = %s AND status <> 'declined'",
            (appointment_id,),
          ).fetchall()
        people_to_tell = [(appointment["organizer_id"], None, "organizer")] + list(rows_people)
        for index, (user_id, token, status) in enumerate(people_to_tell):
          if index:
            time.sleep(PAUSE_SECONDS)
          lines = [f"Reminder: “{appointment['title']}” with {appointment['organizer']}.", "", *_details_lines(appointment)]
          link = page_address()
          if status == "waiting":
            link = api_address(f"/appointment-answer?token={token}")
            lines += ["", "You have not answered yet.", f"Confirm: {link}&answer=confirm", f"Decline: {link}&answer=decline"]
          words = f"Reminder: “{appointment['title']}” on {appointment['when']}."
          if _tell(user_id, f"Reminder: {appointment['title']}", lines, words, link, "reminder"):
            result["sent"] += 1
          else:
            result["failed"] += 1
    finally:
      lock_connection.execute("SELECT pg_advisory_unlock(%s)", (LOCK_NUMBER,))
  return result


# --- the small pages the links open (served by the API, no login) -----------------------------------------


def _page(heading: str, body: str) -> str:
  title = escape(_site_title())
  return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex"><title>{escape(heading)} – {title}</title>
<style>
body {{ font-family: Georgia, serif; max-width: 34rem; margin: 2rem auto; padding: 0 1rem; color: #1d2733; line-height: 1.5; }}
h1 {{ font-size: 1.4rem; }} .site {{ color: #5a6570; font-size: 0.95rem; }}
.details {{ border-left: 3px solid #1a6ebd; padding-left: 0.8rem; margin: 1rem 0; }}
form {{ display: inline-block; margin: 0.5rem 1rem 0.5rem 0; }}
button {{ font: inherit; font-size: 1rem; padding: 0.45rem 1rem; border-radius: 8px; background: none; cursor: pointer;
  border: 1px solid #8a96a3; color: #1d2733; }}
button.primary {{ border-color: #1a6ebd; color: #1a6ebd; font-weight: bold; }}
button:hover {{ background: #eef4fb; }} a {{ color: #1a6ebd; }} .done {{ color: #2f6b2f; font-weight: bold; }}
.problem {{ color: #b3261e; font-weight: bold; }}
.fields label {{ display: block; margin: 0 0 0.8rem; font-weight: bold; }}
.fields input, .fields select, .fields textarea {{ display: block; font: inherit; font-weight: normal; margin-top: 0.25rem;
  padding: 0.35rem 0.5rem; width: 100%; max-width: 22rem; box-sizing: border-box; }}
</style></head><body><p class="site">{title}</p><h1>{escape(heading)}</h1>{body}</body></html>"""


def _button(action: str, label: str, primary: bool) -> str:
  return f'<form method="post" action="{escape(action)}"><button type="submit"{" class=primary" if primary else ""}>{escape(label)}</button></form>'


def problem_page(problem: AppointmentProblem) -> str:
  return _page("This link cannot be used", f"<p>{escape(str(problem))}</p><p><a href=\"{escape(page_address())}\">Open the Appointments page</a></p>")


def invitation_page(token: str, chosen: str | None) -> str:
  """The page an invitation's link opens: what it is, and buttons that answer it (POST)."""
  invitation = invitation_by_token(token)
  details = (
    f"<div class=details><p><strong>{escape(invitation['title'])}</strong><br>{escape(invitation['when'])}<br>"
    f"{escape(invitation['length'])} · with {escape(invitation['organizer'])} · you are {'required' if invitation['required'] else 'optional'}</p>"
    + (f"<p>{escape(invitation['note_text'])}</p>" if invitation["note_text"] else "") + "</div>"
  )
  if invitation["cancelled"]:
    return _page("This appointment was cancelled", details)
  answered = {"confirmed": "You confirmed you will come.", "declined": "You declined."}.get(invitation["status"], "You have not answered yet.")
  base = api_address(f"/appointment-answer?token={token}")
  buttons = []
  for answer_name, label in (("confirm", "Confirm: I will come"), ("decline", "Decline: I cannot come")):
    if chosen in (None, answer_name):
      buttons.append(_button(f"{base}&answer={answer_name}", label, primary=True))
  other = "decline" if chosen == "confirm" else "confirm" if chosen == "decline" else None
  extra = f'<p><a href="{escape(base)}">Answer differently</a></p>' if other else ""
  greeting = f"Hello {escape(invitation['first_name'])}," if invitation["first_name"] else "Hello,"
  files = ""
  if invitation["files"]:
    links = "".join(
      f'<li><a href="{escape(api_address(f"/appointment-file?token={token}&file={each['id']}"))}">{escape(each["name"])}</a></li>'
      for each in invitation["files"]
    )
    files = f"<p><strong>Attached</strong></p><ul>{links}</ul>"
  links = calendar_links({**invitation, "_starts_at": datetime.fromisoformat(invitation["starts_at"])})
  calendar = (
    "<p><strong>Add it to your calendar:</strong> "
    f'<a href="{escape(links["google"])}" target="_blank" rel="noopener noreferrer">Google Calendar</a> · '
    f'<a href="{escape(links["outlook"])}" target="_blank" rel="noopener noreferrer">Outlook.com</a> · '
    f'<a href="{escape(api_address(f"/appointment-calendar?token={token}"))}">Calendar file (Apple Calendar, Outlook and others)</a></p>'
  )
  return _page(
    "Your invitation",
    f"<p>{greeting}</p>{details}{files}{calendar}<p>{escape(answered)}</p>{''.join(buttons)}{extra}"
    f"<p><a href=\"{escape(base)}&amp;answer=reschedule\">Propose another time</a></p>",
  )


def _zone_options(chosen: str) -> str:
  from zoneinfo import available_timezones
  names = sorted(name for name in available_timezones() if "/" in name and not name.startswith(("Etc/", "SystemV/", "posix/", "right/"))) + ["UTC"]
  if chosen not in names:
    names.append(chosen)
  return "".join(
    f'<option value="{escape(name)}"{" selected" if name == chosen else ""}>{escape(name.replace("_", " "))}</option>' for name in names
  )


def reschedule_page(token: str, problem: str = "", values: dict | None = None) -> str:
  """The form a "Propose another time" link opens (no login): a date, a time, a time zone and a message. Opening it
  changes nothing; only sending it (POST) proposes."""
  invitation = invitation_by_token(token)
  details = (
    f"<div class=details><p><strong>{escape(invitation['title'])}</strong><br>Now: {escape(invitation['when'])}<br>"
    f"{escape(invitation['length'])} · with {escape(invitation['organizer'])}</p></div>"
  )
  if invitation["cancelled"]:
    return _page("This appointment was cancelled", details)
  local = datetime.fromisoformat(invitation["starts_at"]).astimezone(ZoneInfo(invitation["timezone"]))
  values = values or {}
  day = values.get("date") or local.date().isoformat()
  hour_minute = values.get("time") or f"{local.hour:02d}:{local.minute:02d}"
  zone_name = values.get("timezone") or invitation["timezone"]
  message = values.get("message") or ""
  action = api_address(f"/appointment-answer?token={token}&answer=reschedule")
  return _page(
    "Propose another time",
    details
    + (f'<p class=problem role=alert>{escape(problem)}</p>' if problem else "")
    + f"""<form method="post" action="{escape(action)}" class=fields>
<label>Date<input type="date" name="date" value="{escape(day)}" required></label>
<label>Time<input type="time" name="time" value="{escape(hour_minute)}" required></label>
<label>Time zone<select name="timezone">{_zone_options(zone_name)}</select></label>
<label>A message for {escape(invitation['organizer'])} (optional)<textarea name="message" maxlength="{MESSAGE_LIMIT}" rows="3">{escape(message)}</textarea></label>
<p>{escape(invitation['organizer'])} decides. If they accept, the appointment moves and everyone is asked to confirm the new time.</p>
<button type="submit" class=primary>Send the proposal</button></form>
<p><a href="{escape(api_address(f'/appointment-answer?token={token}'))}">Back to your invitation</a></p>""",
  )


def reschedule_sent_page(token: str) -> str:
  invitation = invitation_by_token(token)
  return _page(
    "Thank you",
    f"<p class=done>Your proposal was sent. {escape(invitation['organizer'])} will be told and decides; you will hear back.</p>"
    f"<p><a href=\"{escape(api_address(f'/appointment-answer?token={token}'))}\">Back to your invitation</a></p>",
  )


def invitation_answered_page(answer_result: dict, token: str) -> str:
  invitation = invitation_by_token(token)
  words = "You confirmed. See you there." if answer_result["status"] == "confirmed" else "You declined."
  told = f" {invitation['organizer']} will be told." if answer_result["changed"] else ""
  return _page(
    "Thank you",
    f"<p class=done>{escape(words + told)}</p><div class=details><p><strong>{escape(invitation['title'])}</strong><br>"
    f"{escape(invitation['when'])}</p></div><p><a href=\"{escape(api_address(f'/appointment-answer?token={token}'))}\">Change your answer</a></p>",
  )


def proposal_page(token: str, chosen: str | None) -> str:
  proposal = proposal_by_token(token)
  details = (
    f"<div class=details><p><strong>{escape(proposal['title'])}</strong><br>Now: {escape(proposal['when'])}<br>"
    f"Proposed by {escape(proposal['by'])}: <strong>{escape(proposal['proposed_when'])}</strong></p>"
    + (f"<p>Their message: {escape(proposal['message'])}</p>" if proposal["message"] else "") + "</div>"
  )
  if proposal["cancelled"]:
    return _page("This appointment was cancelled", details)
  if proposal["status"] != "waiting":
    words = {"accepted": "You accepted this time.", "declined": "You kept the old time."}.get(proposal["status"], "A newer time was proposed since.")
    return _page("A new time was proposed", details + f"<p>{escape(words)}</p>")
  base = api_address(f"/appointment-proposal?token={token}")
  buttons = []
  for answer_name, label in (("accept", "Accept: move it to this time"), ("decline", "Decline: keep the old time")):
    if chosen in (None, answer_name):
      buttons.append(_button(f"{base}&answer={answer_name}", label, primary=True))
  extra = f'<p><a href="{escape(base)}">Answer differently</a></p>' if chosen in ("accept", "decline") else ""
  return _page(
    "A new time was proposed",
    details + "<p>If you accept, the appointment moves and everyone is asked to confirm the new time.</p>" + "".join(buttons) + extra,
  )


def proposal_answered_page(result: dict) -> str:
  words = "The appointment was moved. Everyone is being asked about the new time." if result["accepted"] else "You kept the old time. They will be told."
  return _page("Thank you", f"<p class=done>{escape(words)}</p><p><a href=\"{escape(page_address())}\">Open the Appointments page</a></p>")


# --- the Drupal Appointments page (administrators; added 2026-12-05 at the owner's request) ---------------------
# An invitee who answered by replying to the email (not with its buttons) can have their answer recorded for them.

ADMIN_STATUSES = ("waiting", "confirmed", "declined")


def admin_list(include_past: bool = False, now: datetime | None = None) -> list[dict]:
  """Every appointment from now on (and the past PAST_DAYS days with include_past), soonest first, with its
  organizer and how many confirmed, declined and have not answered. Names only."""
  now = now or datetime.now(timezone.utc)
  since = now - timedelta(days=PAST_DAYS) if include_past else now
  with connect() as connection:
    rows = connection.execute(
      f"""SELECT {_APPOINTMENT},
        count(i.id) FILTER (WHERE i.status = 'confirmed'), count(i.id) FILTER (WHERE i.status = 'declined'),
        count(i.id) FILTER (WHERE i.status = 'waiting')
      FROM appointments a JOIN users o ON o.id = a.organizer_id LEFT JOIN appointment_invitations i ON i.appointment_id = a.id
      WHERE a.starts_at >= %s GROUP BY a.id, o.id ORDER BY a.starts_at, a.id""",
      (since,),
    ).fetchall()
  listed = []
  for row in rows:
    appointment = _appointment(row[:11])
    appointment["is_past"] = appointment.pop("_starts_at") <= now
    appointment.update({"confirmed": row[11], "declined": row[12], "waiting": row[13]})
    listed.append(appointment)
  return listed


def admin_get(appointment_id: int, now: datetime | None = None) -> dict:
  """One appointment with everyone invited (name, required, answer, who recorded it if an administrator did, how
  the invitation reached them) and its attachments' names."""
  now = now or datetime.now(timezone.utc)
  with connect() as connection:
    appointment = _load(connection, appointment_id)
    if appointment is None:
      raise AppointmentProblem("That appointment was not found.", 404)
    invitations = _invitations(connection, appointment_id, with_delivery=True)
    recorded = dict(connection.execute(
      "SELECT id, answered_by FROM appointment_invitations WHERE appointment_id = %s", (appointment_id,)
    ).fetchall())
  for invitation in invitations:
    invitation["answered_by"] = recorded.get(invitation["id"])
  starts_at = appointment.pop("_starts_at")
  for key in [key for key in appointment if key.startswith("_")]:
    appointment.pop(key)
  appointment["files"] = [each["name"] for each in appointment["files"]]
  appointment["is_past"] = starts_at <= now
  appointment["invitations"] = invitations
  invited = {each["user_id"] for each in invitations}
  with connect() as connection:
    appointment["can_invite"] = [each for each in _people_for(connection, appointment["organizer_id"]) if each["id"] not in invited]
  return appointment


def admin_change(appointment_id: int, changes: dict, by: str, now: datetime | None = None) -> dict:
  """An administrator's changes to a coming appointment that is not cancelled, as `by` (their name):
  changes["answers"] {invitation id: "waiting" | "confirmed" | "declined"} records answers for invitees (who replied to
  the email instead of pressing its buttons); changes["add"] [{user_id, required}] invites more members (open accounts
  with a name; not checked for being busy); changes["remove"] [invitation ids] takes people off it. All in one
  transaction. Returns {"answered": invitation ids now confirmed or declined that changed, "added": how many,
  "removed": [user ids]}, for admin_tell."""
  now = now or datetime.now(timezone.utc)
  by = " ".join(str(by or "").split())[:100] or "an administrator"
  answered, removed, added = [], [], 0
  with connect() as connection:
    row = connection.execute(
      "SELECT cancelled_at, starts_at, organizer_id FROM appointments WHERE id = %s FOR UPDATE", (appointment_id,)
    ).fetchone()
    if row is None:
      raise AppointmentProblem("That appointment was not found.", 404)
    if row[0] is not None:
      raise AppointmentProblem("This appointment was cancelled, so it cannot be changed.", 409)
    if row[1] <= now:
      raise AppointmentProblem("This appointment has already happened, so it cannot be changed.", 409)
    organizer_id = row[2]
    current = {each[0]: (each[1], each[2]) for each in connection.execute(
      "SELECT id, status, user_id FROM appointment_invitations WHERE appointment_id = %s", (appointment_id,)
    ).fetchall()}
    remove = {int(each) for each in changes.get("remove") or []}
    for invitation_id in remove:
      if invitation_id not in current:
        raise AppointmentProblem("That person is not invited to this appointment.", 404)
    for key, status in (changes.get("answers") or {}).items():
      invitation_id = int(key)
      if invitation_id in remove:
        continue
      if invitation_id not in current:
        raise AppointmentProblem("That person is not invited to this appointment.", 404)
      if status not in ADMIN_STATUSES:
        raise AppointmentProblem("An answer must be waiting, confirmed or declined.")
      if current[invitation_id][0] == status:
        continue
      connection.execute(
        """UPDATE appointment_invitations SET status = %s, answered_at = CASE WHEN %s = 'waiting' THEN NULL ELSE %s END,
        answered_by = CASE WHEN %s = 'waiting' THEN NULL ELSE %s END WHERE id = %s""",
        (status, status, now, status, by, invitation_id),
      )
      if status != "waiting":
        answered.append(invitation_id)
    if remove:
      removed = [current[each][1] for each in remove]
      connection.execute("DELETE FROM appointment_invitations WHERE id = ANY(%s)", (list(remove),))
    invited = {user_id for invitation_id, (status, user_id) in current.items() if invitation_id not in remove}
    allowed = {each["id"] for each in _people_for(connection, organizer_id)}
    for each in changes.get("add") or []:
      user_id = int(each.get("user_id") or 0)
      if user_id in invited:
        continue
      if user_id not in allowed:
        raise AppointmentProblem("Only members with an open account and a name can be invited.")
      if len(invited) >= MAX_INVITEES:
        raise AppointmentProblem(f"An appointment can have {MAX_INVITEES} people at most.")
      connection.execute(
        "INSERT INTO appointment_invitations (appointment_id, user_id, required, token) VALUES (%s, %s, %s, %s)",
        (appointment_id, user_id, bool(each.get("required", True)), secrets.token_urlsafe(24)),
      )
      invited.add(user_id)
      added += 1
    if added or remove:
      connection.execute("UPDATE appointments SET updated_at = %s WHERE id = %s", (now, appointment_id))
  return {"answered": answered, "added": added, "removed": removed}


def admin_tell(appointment_id: int, result: dict, by: str, tell: bool) -> dict:
  """After admin_change: invitations go to the people added (always: they cannot answer without one), and, with
  tell, the organizer hears of each answer recorded and of the people taken off, and those people are told."""
  told = {"invited": 0, "organizer": 0, "removed": 0}
  if result["added"]:
    told["invited"] = send_invitations(appointment_id)["sent"]
  if not tell:
    return told
  for invitation_id in result["answered"]:
    told["organizer"] += 1 if tell_organizer(invitation_id) else 0
  if not result["removed"]:
    return told
  with connect() as connection:
    appointment = _load(connection, appointment_id)
    names = dict(connection.execute(
      f"SELECT id, {_NAME.format(table='users')} FROM users WHERE id = ANY(%s)", (result["removed"],)
    ).fetchall())
  if appointment is None:
    return told
  by = " ".join(str(by or "").split()) or "one of the site's administrators"
  for user_id in result["removed"]:
    words = f"You are no longer invited to “{appointment['title']}” on {appointment['when']} (changed by {by})."
    told["removed"] += 1 if _tell(user_id, f"No longer invited: {appointment['title']}", [words], words, page_address(), "removed") else 0
  people_removed = ", ".join(names.get(each, "A member") for each in result["removed"])
  words = f"{people_removed} {'was' if len(result['removed']) == 1 else 'were'} taken off “{appointment['title']}” on {appointment['when']} by {by}, one of the site's administrators."
  told["organizer"] += 1 if _tell(appointment["organizer_id"], f"Changed: {appointment['title']}", [words, "", f"See everyone's answers: {page_address()}"], words, page_address(), "removed") else 0
  return told
