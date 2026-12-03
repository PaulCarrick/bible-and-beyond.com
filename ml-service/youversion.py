"""YouVersion (Bible.com) Platform API (set up 2026-12-03 at the owner's request, not used by any page yet).
https://developers.youversion.com: every request carries the App Key (header X-YVP-App-Key; set on the Drupal
Site settings screen, service_settings "youversion_app_key"). Each Bible must be licensed for the app on
platform.youversion.com (else 403), and wherever its text is shown its copyright must be shown with it (the
Bible's "copyright", else "promotional_content"). YouVersion's terms are not reviewed here: read them before
showing any of its text, and, as with the API.Bible texts, never store it in our database or send it to an AI
until they say that is allowed. Answers are kept in memory for 10 minutes; YouVersion asks for caching."""

import threading
import time

import httpx

from service_settings import get_setting

API_ADDRESS = "https://api.youversion.com/v1"
TIMEOUT_SECONDS = 15
CACHE_SECONDS = 600
# One more try after a 429 when YouVersion asks to wait no longer than this.
RETRY_LONGEST_WAIT = 5

_cache: dict = {}
_lock = threading.Lock()


class YouVersionProblem(Exception):
  """A request could not be answered; the text is fit to show an administrator. status: YouVersion's answer."""

  def __init__(self, message: str, status: int | None = None):
    super().__init__(message)
    self.status = status


def app_key() -> str:
  return (get_setting("youversion_app_key") or "").strip()


def is_configured() -> bool:
  return bool(app_key())


def get(path: str, params: dict | None = None) -> dict:
  """GET https://api.youversion.com/v1/<path> as JSON, kept 10 minutes."""
  key = app_key()
  if not key:
    raise YouVersionProblem("No YouVersion App Key is set (Site settings, YouVersion).")
  wanted = (key, path, tuple(sorted((params or {}).items())))
  with _lock:
    kept = _cache.get(wanted)
    if kept and kept[0] > time.monotonic():
      return kept[1]
  for attempt in range(2):
    try:
      response = httpx.get(
        f"{API_ADDRESS}/{path.lstrip('/')}", params=params, headers={"X-YVP-App-Key": key}, timeout=TIMEOUT_SECONDS,
      )
    except httpx.HTTPError as error:
      raise YouVersionProblem(f"YouVersion could not be reached ({type(error).__name__}).") from error
    if response.status_code == 429 and attempt == 0:
      # The body is plain text, not JSON; Retry-After says how long to wait.
      wait = response.headers.get("Retry-After", "")
      if wait.isdigit() and int(wait) <= RETRY_LONGEST_WAIT:
        time.sleep(int(wait))
        continue
    break
  if response.status_code != 200:
    raise YouVersionProblem(_explain(response.status_code), response.status_code)
  answer = response.json()
  with _lock:
    _cache[wanted] = (time.monotonic() + CACHE_SECONDS, answer)
  return answer


def _explain(status: int) -> str:
  return {
    401: "YouVersion did not accept the App Key (check it on Site settings).",
    403: "YouVersion refused: that Bible is not licensed for this app, or the feature is not enabled for it.",
    404: "YouVersion has no such Bible or passage (a passage cannot run into the next chapter).",
    412: "The YouVersion app is archived (platform.youversion.com).",
    422: "YouVersion said the request was missing something.",
    429: "YouVersion is limiting requests from this site for now; try again later.",
  }.get(status, f"YouVersion answered {status}.")


def list_bibles(language: str = "en") -> list[dict]:
  """The Bibles in one language: id, abbreviation, title and copyright (every page of the list)."""
  bibles = []
  params = {"language_ranges[]": language, "page_size": 99}
  while True:
    answer = get("bibles", params)
    bibles += [
      {
        "id": bible.get("id"), "abbreviation": bible.get("abbreviation"), "title": bible.get("title"),
        "copyright": bible.get("copyright") or bible.get("promotional_content") or "",
      }
      for bible in answer.get("data", [])
    ]
    token = answer.get("next_page_token")
    if not token or len(bibles) >= 2000:
      return bibles
    params = {**params, "page_token": token}


def passage(bible_id: int, reference: str, html: bool = False) -> dict:
  """A passage in USFM form ("JHN.3.16", "JHN.3.16-18"): {id, reference, content}, with the Bible's copyright
  line, which must be shown with the text."""
  answer = get(f"bibles/{int(bible_id)}/passages/{reference}", {"format": "html" if html else "text"})
  bible = get(f"bibles/{int(bible_id)}")
  return {**answer, "copyright": bible.get("copyright") or bible.get("promotional_content") or ""}
