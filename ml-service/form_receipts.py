"""A note to the member when their form comes in, or when a copy of theirs sent from its PDF's Submit button is
refused (added 2026-12-16 at the owner's request: a PDF reader may hide the site's reply, as Acrobat's "Some features
have been disabled" bar did, so the member must hear some other way).

It goes the way the member chose on My account (sms.deliver): an email to a confirmed address, a text, or both. Only
members with an open account get one, that is a form sent from a copy downloaded while logged in (sent from its
Submit button or uploaded by an administrator), or filled in on the site. It names the form and links to My forms; it never holds the answers. It runs in a
thread of its own, so whoever sent the form is answered at once; a failure is logged without addresses.
FORM_RECEIPTS=off stops them (the tests set it).
"""

import logging
import os
import threading
from email.message import EmailMessage

import pii
import sms
from contact import MailUnavailable, load_mail_settings, send_email
from search import connect
from site_settings import get_public_settings

logger = logging.getLogger(__name__)


def is_off() -> bool:
  return os.environ.get("FORM_RECEIPTS", "on").strip().lower() == "off"


def compose(title: str, received: bool, reason: str = "") -> tuple[str, list[str], str]:
  """(subject, the email's lines, the text's words) of the note about one form."""
  link = sms.site_address("/my-forms")
  if received:
    subject = f"We received your form “{title}”"
    lines = [
      f"Thank you. Your form “{title}” came in and was received.",
      "",
      f"You can see what you sent on My forms: {link}",
    ]
    words = f"We received your form “{title}”. See it on My forms:"
  else:
    subject = f"Your form “{title}” was not received"
    lines = [
      f"Your form “{title}” was sent from the PDF, but it could not be taken:",
      "",
      reason,
      "",
      f"Please go to My forms, download the form again, fill it in and send it, or fill it in on the site: {link}",
    ]
    words = f"Your form “{title}” was not received: {reason} Please try again from My forms:"
  return subject, lines, words


def tell(user_id: int, title: str, received: bool, reason: str = "") -> bool:
  """Sends the note now. Returns whether it reached the member some way."""
  subject, lines, words = compose(title, received, reason)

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
    site = sms.site_address("/")
    email.set_content("\n".join([*lines, "", "--", f"Sent by {get_public_settings()['title']}: {site}"]) + "\n")
    send_email(settings, email)

  with connect() as connection:
    row = connection.execute("SELECT 1 FROM users WHERE id = %s AND disabled_at IS NULL", (user_id,)).fetchone()
  if row is None:
    return False
  try:
    sent = sms.deliver(user_id, send_the_email, words, sms.site_address("/my-forms"))
  except Exception as problem:
    logger.warning("The note about a form to member %s was not sent (%s).", user_id, type(problem).__name__)
    return False
  return bool(sent["email"] or sent["text"])


def tell_later(user_id: int | None, title: str, received: bool, reason: str = "") -> None:
  if is_off() or not user_id:
    return
  threading.Thread(target=tell, args=(user_id, title, received, reason), daemon=True).start()
