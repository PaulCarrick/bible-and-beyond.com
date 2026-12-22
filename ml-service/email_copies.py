""""Send me a copy" (added 2026-12-22 at the owner's request): a checkbox, unticked to start, wherever a person sends or
schedules an email. It is left out only where the sender leads the group or team the email goes to, as the leader gets
a copy of every group email already.

- **One copy for each send**, however many people it went to, only by email and only once it reached someone. The copy
  is the email as it went, addressed to the sender, with a line saying who it went to.
- A copy that cannot be sent never undoes or stops the sending: it is logged and the page says so.
- **Kept for later** (table email_copies, migration 161): who wants a copy of a scheduled group email or of a task's
  reminders, as their Drupal user id and email address (encrypted, pii.py). Several administrators may each want one;
  saving the form changes only one's own. Without a choice in the details nothing changes.
"""

import copy
import logging
from email.message import EmailMessage
from html import escape

import pii

logger = logging.getLogger("email_copies")

# What a kept choice belongs to: the column of email_copies.
KEPT_FOR = ("schedule_id", "task_id")


def wanted(details: dict) -> str:
  """The address of the administrator who ticked "Send me a copy" (details["send_copy"], with Drupal's "copy_to":
  their uid and email), or "" for no copy."""
  if details.get("send_copy") is not True:
    return ""
  return str((details.get("copy_to") or {}).get("email") or "").strip()


def copy_of(email: EmailMessage, address: str, note: str) -> EmailMessage:
  """The email as it went, addressed to address, with the note (a sentence) at its foot."""
  copied = copy.deepcopy(email)
  # A copy is an email of its own, and has nobody's stop link.
  for header in ("To", "Message-ID", "Date", "List-Unsubscribe", "List-Unsubscribe-Post"):
    del copied[header]
  copied["To"] = address
  plain = copied.get_body(preferencelist=("plain",))
  if plain is not None:
    plain.set_content(f"{plain.get_content().rstrip()}\n\n--\n{note}\n")
  html = copied.get_body(preferencelist=("html",))
  if html is not None:
    content, foot = html.get_content(), f"<hr><p>{escape(note)}</p>"
    before, end, after = content.rpartition("</body>")
    html.set_content(before + foot + end + after if end else content + foot, subtype="html")
  return copied


def send(send_email, settings: dict, email: EmailMessage, address: str, note: str) -> bool:
  """Sends the copy with the caller's send_email. Returns whether it went; a failure is only logged."""
  try:
    send_email(settings, copy_of(email, address, note))
    return True
  except Exception as problem:
    logger.error("A sender's copy was not sent: %s", type(problem).__name__)
    return False


def names(people: list[str]) -> str:
  """Names in words: "Ann", "Ann and Bob", "Ann, Bob and Pat"."""
  return people[0] if len(people) == 1 else ", ".join(people[:-1]) + " and " + people[-1]


# --- kept choices -------------------------------------------------------------------------------------------


def keep(connection, kept_for: str, item_id: int, details: dict) -> None:
  """Keeps, or takes away, the choice of the administrator saving the form."""
  assert kept_for in KEPT_FOR
  admin_uid = int((details.get("copy_to") or {}).get("uid") or 0)
  if "send_copy" not in details or not admin_uid:
    return
  connection.execute(f"DELETE FROM email_copies WHERE {kept_for} = %s AND admin_uid = %s", (item_id, admin_uid))
  address = wanted(details)
  if address:
    connection.execute(
      f"INSERT INTO email_copies ({kept_for}, admin_uid, email) VALUES (%s, %s, %s)", (item_id, admin_uid, pii.encrypt(address))
    )


def kept_uids(connection, kept_for: str, item_id: int) -> list[int]:
  """The Drupal users who get a copy (the form ticks the box for one of them)."""
  assert kept_for in KEPT_FOR
  rows = connection.execute(f"SELECT admin_uid FROM email_copies WHERE {kept_for} = %s ORDER BY admin_uid", (item_id,)).fetchall()
  return [row[0] for row in rows]


def kept_addresses(connection, kept_for: str, item_id: int, leave_out_uid: int | None = None) -> list[str]:
  """The addresses the copies go to; leave_out_uid: a group's leader, who has a copy already."""
  assert kept_for in KEPT_FOR
  rows = connection.execute(
    f"SELECT email FROM email_copies WHERE {kept_for} = %s AND admin_uid IS DISTINCT FROM %s::int ORDER BY id", (item_id, leave_out_uid)
  ).fetchall()
  return [pii.decrypt(row[0]) for row in rows]
