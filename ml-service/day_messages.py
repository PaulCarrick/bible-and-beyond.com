"""A message to the people scheduled on one date (added 2026-11-23 at the owner's request): "Message a day" on the
Drupal Scheduled tasks page. Choose a date (from the dates that have something scheduled), untick anyone to leave
out, write the message in the editor and choose a signature. Each person gets it the way they chose on My account
(email to a confirmed address, text, or both; scheduled_tasks._ways), and a failed text falls back to email as task
reminders do. [FIRST_NAME], [LAST_NAME] and [FULL_NAME] are filled in for each person (scheduled_tasks.fill_names).
Nothing is kept but the Drupal log line; the message is not stored.

The dates and people are those of the tasks the Drupal user may see (owner_uid; None for an administrator).
"""

import logging
import time
from pathlib import Path
from datetime import date
from email.message import EmailMessage
from html import escape

import email_copies
import message_files
import planning_center_places
import sms
from admin_tasks import TaskProblem
from contact import MailUnavailable, load_mail_settings, send_email
from formatted_text import FormattedTextProblem, clean, one_line
from scheduled_tasks import _user_label, _ways, date_label, fill_names
import pii
from search import connect
from site_settings import get_public_settings

logger = logging.getLogger(__name__)

PAUSE_SECONDS = 0.5
SUBJECT_LIMIT = 200
MAX_PEOPLE = 300


def dates(owner_uid: int | None = None, today: date | None = None) -> list[dict]:
  """The dates from today on that have something scheduled, soonest first: {value, label, people}. The places imported
  from Planning Center on the site's tasks count too (planning_center_places.py; 2026-12-21)."""
  today = today or date.today()
  with connect() as connection:
    rows = connection.execute(
      """
      SELECT DISTINCT s.on_date, s.user_id FROM admin_scheduled_tasks s JOIN admin_tasks t ON t.id = s.task_id
      JOIN users u ON u.id = s.user_id AND u.disabled_at IS NULL
      WHERE s.on_date >= %(today)s AND (%(owner)s::int IS NULL OR t.owner_uid = %(owner)s)
      """,
      {"today": today, "owner": owner_uid},
    ).fetchall()
    imported = planning_center_places.places(connection, owner_uid=owner_uid, start=today)
  people_of: dict[date, set[int]] = {}
  for day, user_id in rows:
    people_of.setdefault(day, set()).add(user_id)
  for place in imported:
    people_of.setdefault(place["on_date"], set()).add(place["user_id"])
  return [{"value": day.isoformat(), "label": date_label(day), "people": len(people_of[day])} for day in sorted(people_of)]


def people(on_date: date, owner_uid: int | None = None) -> list[dict]:
  """The people scheduled on that date, once each, by name: {id, label, tasks (their task names), reachable}."""
  with connect() as connection:
    rows = connection.execute(
      """
      SELECT u.id, COALESCE(NULLIF(trim(concat_ws(' ', u.first_name, u.last_name)), ''), ''), COALESCE(u.email, u.phone),
             array_agg(t.name ORDER BY lower(t.name)), u.disabled_at IS NULL
      FROM admin_scheduled_tasks s JOIN admin_tasks t ON t.id = s.task_id JOIN users u ON u.id = s.user_id
      WHERE s.on_date = %(day)s AND (%(owner)s::int IS NULL OR t.owner_uid = %(owner)s) AND u.disabled_at IS NULL
      GROUP BY u.id ORDER BY u.id
      """,
      {"day": on_date, "owner": owner_uid},
    ).fetchall()
    imported = planning_center_places.places(connection, owner_uid=owner_uid, start=on_date, end=on_date)
  # The places imported from Planning Center on the site's tasks (planning_center_places.py; 2026-12-21): their
  # people are added, or their tasks to a person already listed.
  found = {row[0]: [row[0], row[1], row[2], list(row[3]), row[4]] for row in rows}
  for place in imported:
    person = found.setdefault(place["user_id"], [place["user_id"], place["name"], place["email"] or place["phone"], [], True])
    if place["task_name"] not in person[3]:
      person[3] = sorted(person[3] + [place["task_name"]], key=str.lower)
  # The address or phone is kept encrypted (pii.py): decrypted here, then by name, else address or phone.
  rows = sorted(((row[0], row[1], pii.decrypt(row[2]) or "", row[3], row[4]) for row in found.values()), key=lambda row: (row[1] or row[2]).lower())
  return [{"id": row[0], "label": _user_label(row[1], row[2]), "tasks": list(row[3]), "open": row[4]} for row in rows]


def _signature(signature_id, sender_uid: int) -> dict | None:
  if signature_id in (None, ""):
    return None
  try:
    signature_id = int(signature_id)
  except (TypeError, ValueError) as error:
    raise TaskProblem("Choose one of your signatures, or no signature.") from error
  with connect() as connection:
    row = connection.execute(
      "SELECT html, text FROM admin_signatures WHERE id = %s AND owner_uid = %s", (signature_id, sender_uid)
    ).fetchone()
  if row is None:
    raise TaskProblem("That signature is not one of yours (it may have been deleted).")
  return {"html": row[0], "text": row[1]}


def compose(settings: dict, message: dict, person: dict) -> EmailMessage:
  """One person's email: To them, Reply-To the sender, the message with their name filled in, the signature and a
  one-line foot."""
  first, last = person["first_name"], person["last_name"]
  html = fill_names(message["html"], first, last, html=True)
  text = fill_names(message["text"], first, last)
  signature = message.get("signature")
  if signature:
    html += signature["html"]
    text += f"\n\n{signature['text']}"
  title = get_public_settings()["title"]
  foot = f"Sent by {message['sender_name'] or title} to the people scheduled on {message['day_label']}, through {title}."
  email = EmailMessage()
  email["Subject"] = fill_names(message["subject"], first, last)
  email["From"] = settings["from_address"]
  email["To"] = person["address"]
  if message.get("sender_email"):
    email["Reply-To"] = message["sender_email"]
  # "Add the “Sent by …” line" (2026-11-23): unticked, the email ends with the message (and signature).
  if message.get("show_sent_by", True):
    email.set_content(f"{text}\n\n--\n{foot}\n")
    email.add_alternative(f"<html><body>{html}<hr><p>{escape(foot)}</p></body></html>", subtype="html")
  else:
    email.set_content(f"{text}\n")
    email.add_alternative(f"<html><body>{html}</body></html>", subtype="html")
  # The attached files (message_files.py), each as itself.
  for attachment in message.get("attachments") or []:
    maintype, subtype = attachment["type"].split("/", 1)
    email.add_attachment(Path(attachment["path"]).read_bytes(), maintype=maintype, subtype=subtype, filename=attachment["name"])
  # "Send the sign-up sheet" (2026-11-30): the day's sheet of each group this person serves in that day.
  for file_name, pdf in person.get("sheets") or []:
    email.add_attachment(pdf, maintype="application", subtype="pdf", filename=file_name)
  return email


def _groups_of_people(on_date: date, user_ids: set[int], owner_uid: int | None) -> dict[int, list[int]]:
  """For each chosen person, the groups of the tasks they are scheduled for on that date (tasks with no group have no
  sheet), among the tasks the sender may see."""
  with connect() as connection:
    rows = connection.execute(
      """SELECT DISTINCT s.user_id, t.group_id FROM admin_scheduled_tasks s JOIN admin_tasks t ON t.id = s.task_id
      WHERE s.on_date = %(day)s AND s.user_id = ANY(%(users)s) AND t.group_id IS NOT NULL
        AND (%(owner)s::int IS NULL OR t.owner_uid = %(owner)s)
      ORDER BY 2""",
      {"day": on_date, "users": sorted(user_ids), "owner": owner_uid},
    ).fetchall()
    imported = planning_center_places.places(connection, owner_uid=owner_uid, start=on_date, end=on_date)
  groups: dict[int, list[int]] = {}
  for user_id, group_id in rows:
    groups.setdefault(user_id, []).append(group_id)
  # Their places imported from Planning Center (planning_center_places.py) bring their tasks' groups' sheets too.
  for place in imported:
    if place["user_id"] in user_ids and place["group_id"] is not None:
      if place["group_id"] not in groups.setdefault(place["user_id"], []):
        groups[place["user_id"]] = sorted(groups[place["user_id"]] + [place["group_id"]])
  return groups


def send(details: dict, sender_uid: int, owner_uid: int | None = None, attachments: list[tuple[str, str]] | None = None) -> dict:
  """Sends the message to the chosen people of a date. details: on_date, user_ids, subject, message ({html} or
  {text}), signature_id, sender_name, sender_email, send_sheet (true attaches the day's sign-up sheet, as a task's
  reminder does), send_copy ("Send me a copy", email_copies.py: one copy, of the first person's email, to sender_email).
  attachments: uploaded files [(path, name)], attached to the emails; a text gets the first picture
  as an MMS and a link to download them (message_files.py). Returns {sent: [{label, how}], not_sent: [{label, why}],
  sheet_problems: [why a sheet could not be made]}, and with send_copy whether the copy went (copied)."""
  if not isinstance(details, dict):
    raise TaskProblem("The message could not be read.")
  try:
    on_date = date.fromisoformat(str(details.get("on_date") or ""))
  except ValueError as error:
    raise TaskProblem("Choose a date.") from error
  try:
    subject = one_line(details.get("subject"), "subject", SUBJECT_LIMIT)
    words = clean(details.get("message"), "message", required=True)
  except FormattedTextProblem as problem:
    raise TaskProblem(str(problem)) from problem
  chosen = {int(user_id) for user_id in (details.get("user_ids") or []) if str(user_id).isdigit()}
  if not chosen:
    raise TaskProblem("Tick at least one person to send it to.")
  if len(chosen) > MAX_PEOPLE:
    raise TaskProblem(f"Send to at most {MAX_PEOPLE} people at a time.")
  scheduled = {person["id"]: person for person in people(on_date, owner_uid)}
  if not chosen <= set(scheduled):
    raise TaskProblem("Someone ticked is not scheduled on that date (the list may have changed). Choose the date again.")
  message = {
    "subject": subject, "html": words["html"], "text": words["text"], "day_label": date_label(on_date),
    "signature": _signature(details.get("signature_id"), sender_uid),
    "sender_name": " ".join(str(details.get("sender_name") or "").split())[:200],
    "sender_email": str(details.get("sender_email") or "").strip()[:320],
    "show_sent_by": details.get("show_sent_by", True) is not False,
  }
  try:
    files = message_files.keep(attachments or [])
  except message_files.AttachmentProblem as problem:
    raise TaskProblem(str(problem)) from problem
  message["attachments"] = files["files"] if files else []
  text_link = message_files.download_address(files["key"]) if files else ""
  picture_url = message_files.picture_address(files["key"]) if files and files["picture"] else None
  with connect() as connection:
    rows = connection.execute(
      """SELECT id, first_name, last_name, email, email_verified_at IS NOT NULL, disabled_at IS NOT NULL
      FROM users WHERE id = ANY(%s)""",
      (sorted(chosen),),
    ).fetchall()
  # The addresses are kept encrypted (pii.py).
  rows = [(row[0], row[1], row[2], pii.decrypt(row[3]), row[4], row[5]) for row in rows]
  # "Send the sign-up sheet" (2026-11-30, the owner's request; not kept, unticked to start): as on a task's reminder,
  # each email carries the day's sheet of the group of each task the person has that day (filled in, emails and
  # phones hidden, the group's saved notes); each sheet made once. A text cannot carry it.
  sheets_by_person: dict[int, list] = {}
  sheet_problems: list[str] = []
  if details.get("send_sheet") is True:
    import signup_sheet
    made: dict = {}
    for user_id, group_ids in _groups_of_people(on_date, chosen, owner_uid).items():
      for group_id in group_ids:
        if group_id not in made:
          try:
            made[group_id] = signup_sheet.day_sheet(group_id, on_date)
          except signup_sheet.SheetProblem as problem:
            made[group_id] = None
            sheet_problems.append(str(problem))
          except Exception as failure:  # never stop the sending
            made[group_id] = None
            logger.error("Sign-up sheet for group %s on %s not made: %s", group_id, on_date, type(failure).__name__)
            sheet_problems.append("A sign-up sheet could not be made (the details are in the server's log).")
        if made[group_id]:
          sheets_by_person.setdefault(user_id, []).append(made[group_id])
  settings = None
  reached: list[dict] = []
  result = {"sent": [], "not_sent": [], "sheet_problems": sheet_problems}
  for index, (user_id, first_name, last_name, address, confirmed, closed) in enumerate(sorted(rows, key=lambda row: scheduled[row[0]]["label"].lower())):
    label = scheduled[user_id]["label"]
    if index:
      time.sleep(PAUSE_SECONDS)
    by_email, number, problem = _ways(user_id, address, confirmed, closed)
    if problem is not None:
      result["not_sent"].append({"label": label, "why": problem.removeprefix("Not sent: ")})
      continue
    person = {"first_name": first_name, "last_name": last_name, "address": address, "sheets": sheets_by_person.get(user_id, [])}

    reasons = []

    def email_it() -> bool:
      nonlocal settings
      try:
        settings = settings or load_mail_settings()
        send_email(settings, compose(settings, message, person))
        return True
      except MailUnavailable as failure:
        reasons.append(f"the email: {failure}")
        return False
      except Exception as failure:
        logger.error("A day message to user %s was not emailed: %s", user_id, type(failure).__name__)
        reasons.append("the email could not be sent (the details are in the server's log)")
        return False

    went = []
    if by_email and email_it():
      went.append("email")
    if number:
      words_of_text = fill_names(f"{subject}: {message['text']}", first_name, last_name)
      try:
        if sms.send_text(number, sms.compose(words_of_text, text_link), picture_url):
          went.append("text")
        else:
          reasons.append("the text could not be sent")
      except Exception as failure:
        logger.error("A day message to user %s was not texted: %s", user_id, type(failure).__name__)
        reasons.append("the text could not be sent")
      # Texts only and the text failed: by email instead, if their address is confirmed (as task reminders).
      if "text" not in went and not by_email and address and confirmed and email_it():
        went.append("email")
    if went:
      result["sent"].append({"label": label, "how": " and ".join(went)})
      reached.append(person | {"name": " ".join(filter(None, (first_name, last_name))) or label})
    else:
      result["not_sent"].append({"label": label, "why": "; ".join(reasons) or "it could not be sent"})
  if details.get("send_copy") is True and message["sender_email"]:
    result["copied"] = bool(reached) and _copy_sender(settings, message, reached)
  return result


def _copy_sender(settings: dict | None, message: dict, reached: list[dict]) -> bool:
  """The sender's one copy: the first person's email, saying everyone it went to."""
  first = reached[0]
  note = f"This is your copy, as it went to {first['name']}."
  if len(reached) > 1:
    note = f"This is your copy, as it went to {first['name']}. The message went to {email_copies.names([person['name'] for person in reached])}."
  try:
    settings = settings or load_mail_settings()
  except MailUnavailable:
    return False
  email = compose(settings, message, {**first, "address": message["sender_email"]})
  return email_copies.send(send_email, settings, email, message["sender_email"], note)
