"""Sends the link that finishes logging in to the Drupal admin site (two-step login, required there since
2026-12-01; the Drupal side is TwoStepLogin in the bible_admin module). Drupal cannot send email or texts itself,
so it runs this tool, which sends them the way the rest of the site does: email with Drupal's email settings
(contact.send_plain_message), texts through Telnyx (sms.send_text).

The details go on the standard input as JSON (the link is a secret, so never as an argument):
    {"way": "email" | "sms", "to": address or +15551234567, "link": "https://...", "minutes": 15}

Prints one JSON object: {"ok": true}, or {"ok": false, "error": ...} with an exit status that is not 0.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import sms  # noqa: E402
from contact import MailUnavailable, send_plain_message  # noqa: E402
from site_settings import get_public_settings  # noqa: E402


def send(details: dict) -> None:
  way, to, link = details.get("way"), str(details.get("to") or ""), str(details.get("link") or "")
  minutes = int(details.get("minutes") or 15)
  if not to or not link.startswith(("https://", "http://")):
    raise ValueError("The login link could not be sent.")
  title = get_public_settings()["title"]
  if way == "email":
    send_plain_message(
      to,
      f"Your link to log in to the {title} admin site",
      f"To finish logging in to the {title} admin site, open this link and press “Yes, log me in”:\n\n{link}\n\n"
      f"The link works once and for {minutes} minutes. It logs in the browser where you typed your password, "
      "whichever device you open it on.\n\n"
      "If you did not just try to log in, do not open it: someone may know your password, so please change it.\n",
    )
  elif way == "sms":
    number = sms.texting_number(to)
    if number is None or not sms.is_configured():
      raise ValueError("Texts cannot be sent from this site. Please choose email.")
    text = (
      f"{title} admin: to finish logging in, open {link} (it works once, for {minutes} minutes). If you did not just "
      "try to log in, ignore this and change your password."
    )
    if not sms.send_text(number, text):
      raise ValueError("The text could not be sent. Please try again, or choose email.")
  else:
    raise ValueError("Please choose email or a text message.")


def main() -> int:
  try:
    details = json.loads(sys.stdin.read())
    if not isinstance(details, dict):
      raise ValueError("The login link could not be sent.")
    send(details)
  except MailUnavailable:
    print(json.dumps({"ok": False, "error": "The email could not be sent. Please try again, or choose a text message."}))
    return 1
  except (ValueError, json.JSONDecodeError) as problem:
    print(json.dumps({"ok": False, "error": str(problem) or "The login link could not be sent."}))
    return 1
  except Exception as problem:  # noqa: BLE001 (the cause goes to the error output, which Drupal logs)
    print(f"Login link not sent: {type(problem).__name__}", file=sys.stderr)
    print(json.dumps({"ok": False, "error": "The login link could not be sent. Please try again."}))
    return 1
  print(json.dumps({"ok": True}))
  return 0


if __name__ == "__main__":
  sys.exit(main())
