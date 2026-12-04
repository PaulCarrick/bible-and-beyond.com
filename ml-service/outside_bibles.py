"""The Bibles that come from outside the site, YouVersion's (youversion_reader.py) and API.Bible's (api_bible.py), as
the Bibles admin page lists them, and the ones the administrators hid there (added 2026-12-04 at the owner's request:
"display all bibles including the ones from bible.app and api.bible, so I can hide the ones I don't want").

A hidden one is kept in hidden_bibles (migration 098) and left out of every list on the public site: the YouVersion
list (youversion_reader.reader_bibles, which the reader, the card maker, the verse popups, the Verse of the day and the
verse a day all use) and the search page's API.Bible Bibles (/translations); a search in one is refused. Hiding takes
effect within HIDDEN_SECONDS. Nothing of a hidden Bible is deleted (its kept chapters stay), and showing it again
brings it back.
"""

import threading
import time

from search import connect

HIDDEN_SECONDS = 10
_memory = {"codes": None, "read_at": 0.0}
_lock = threading.Lock()


class OutsideBibleProblem(Exception):
  """Something the page refuses, with words fit to show the administrator."""


def hidden_codes() -> set[str]:
  """The codes of the hidden Bibles (upper case), read again every HIDDEN_SECONDS."""
  with _lock:
    if _memory["codes"] is not None and time.monotonic() - _memory["read_at"] < HIDDEN_SECONDS:
      return set(_memory["codes"])
  try:
    with connect() as connection:
      codes = {row[0].upper() for row in connection.execute("SELECT code FROM hidden_bibles").fetchall()}
  except Exception:
    codes = set(_memory["codes"] or ())
  with _lock:
    _memory["codes"], _memory["read_at"] = codes, time.monotonic()
  return codes


def is_hidden(code: str) -> bool:
  return (code or "").upper() in hidden_codes()


def forget() -> None:
  with _lock:
    _memory["codes"] = None


def list_all() -> list[dict]:
  """Every outside Bible, shown or hidden: {code, name, abbreviation, source ("youversion" or "api_bible"), hidden}."""
  import youversion_reader
  from api_bible import API_BIBLES

  hidden = hidden_codes()
  found = [
    {"code": bible["code"], "name": bible["name"], "abbreviation": bible.get("abbreviation", ""), "source": "youversion"}
    for bible in youversion_reader.all_reader_bibles()
  ]
  found += [
    {"code": code, "name": bible["name"], "abbreviation": code, "source": "api_bible"} for code, bible in API_BIBLES.items()
  ]
  return [{**bible, "hidden": bible["code"].upper() in hidden} for bible in found]


def set_hidden(code: str, hidden: bool, by: str = "") -> dict:
  """Hides or shows one outside Bible. Returns it."""
  code = (code or "").strip().upper()
  bible = next((each for each in list_all() if each["code"].upper() == code), None)
  if bible is None:
    raise OutsideBibleProblem(f"There is no Bible {code} from YouVersion or API.Bible.")
  with connect() as connection:
    if hidden:
      connection.execute(
        "INSERT INTO hidden_bibles (code, hidden_by) VALUES (%s, %s) ON CONFLICT (code) DO NOTHING", (code, by[:200])
      )
    else:
      connection.execute("DELETE FROM hidden_bibles WHERE code = %s", (code,))
  forget()
  return {**bible, "hidden": hidden}
