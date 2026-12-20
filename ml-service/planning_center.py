"""Planning Center (planningcenteronline.com) API (set up 2026-12-05 at the owner's request): People, Groups and Services (who is scheduled). https://developer.planning.center/docs: a JSON:API
at https://api.planningcenteronline.com, signed in with a Personal Access Token, its Application ID and Secret as
HTTP Basic (Site settings, Planning Center; service_settings "planning_center_app_id", "planning_center_secret").
It sees what the account that made the token may see, so make it with a user given only the products and
permissions the site needs. Limit: about 100 requests every 20 seconds; a 429 says how long to wait. Answers are
kept in memory for a minute. What comes back is members' personal information: keep it out of logs, and encrypt
addresses and phones (pii.py) before storing any. It only reads, except post(), which sends a member's answers to a
People form (planning_center_forms.py, 2026-12-17)."""

import re
import threading
import time
from collections import deque
from urllib.parse import quote

import httpx

from service_settings import get_setting

API_ADDRESS = "https://api.planningcenteronline.com"
TIMEOUT_SECONDS = 20
CACHE_SECONDS = 60
PER_PAGE = 100
# One more try after a 429 when Planning Center asks to wait no longer than this.
RETRY_LONGEST_WAIT = 20
# Planning Center asks every request to name its client.
USER_AGENT = "Bible and Beyond site (https://github.com/freestudy-bible/freestudy.bible)"
# A schedule's status letters (Services team members).
STATUSES = {"C": "confirmed", "U": "unconfirmed", "D": "declined"}

_cache: dict = {}
_lock = threading.Lock()
# A background job (planning_center_sync.py) sets a pace with set_pace: at most "most" requests in any "seconds",
# waiting out a 429 up to "tries" times, and answers kept for "keep" seconds. None for the web pages, which ask
# little and must not wait long.
_pace: dict | None = None
_sent: deque = deque()


def set_pace(most: int, seconds: float, tries: int = 6, longest_wait: int = 120, keep: int = CACHE_SECONDS) -> None:
  """Keeps this process to `most` requests every `seconds` (Planning Center allows about 100 every 20 seconds for
  the whole token, shared with the web pages, so a background job takes a part of it)."""
  global _pace
  _pace = {"most": most, "seconds": seconds, "tries": tries, "longest_wait": longest_wait, "keep": keep}
  _sent.clear()


def _wait_turn() -> None:
  """With a pace set, waits until one more request keeps within it."""
  if not _pace:
    return
  while True:
    now = time.monotonic()
    while _sent and _sent[0] <= now - _pace["seconds"]:
      _sent.popleft()
    if len(_sent) < _pace["most"]:
      _sent.append(now)
      return
    time.sleep(_sent[0] + _pace["seconds"] - now + 0.01)


class PlanningCenterProblem(Exception):
  """A request could not be answered; the text is fit to show an administrator. status: Planning Center's answer."""

  def __init__(self, message: str, status: int | None = None):
    super().__init__(message)
    self.status = status


def _credentials() -> tuple[str, str]:
  return (get_setting("planning_center_app_id") or "").strip(), (get_setting("planning_center_secret") or "").strip()


def is_configured() -> bool:
  return all(_credentials())


def get(path: str, params: dict | None = None) -> dict:
  """GET https://api.planningcenteronline.com/<path> (or a full address of it, such as a next-page link) as
  JSON, kept a minute."""
  app_id, secret = _credentials()
  if not (app_id and secret):
    raise PlanningCenterProblem("No Planning Center Application ID and Secret are set (Site settings, Planning Center).")
  if "://" in path and not path.startswith(API_ADDRESS + "/"):
    raise PlanningCenterProblem("Only Planning Center's own API is asked.")
  address = path if "://" in path else f"{API_ADDRESS}/{path.lstrip('/')}"
  wanted = (app_id, address, tuple(sorted((params or {}).items())))
  with _lock:
    kept = _cache.get(wanted)
    if kept and kept[0] > time.monotonic():
      return kept[1]
  tries = _pace["tries"] if _pace else 2
  longest_wait = _pace["longest_wait"] if _pace else RETRY_LONGEST_WAIT
  for attempt in range(tries):
    _wait_turn()
    try:
      response = httpx.get(
        address, params=params, auth=(app_id, secret), headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT_SECONDS,
      )
    except httpx.HTTPError as error:
      raise PlanningCenterProblem(f"Planning Center could not be reached ({type(error).__name__}).") from error
    if response.status_code == 429 and attempt < tries - 1:
      wait = response.headers.get("Retry-After", "")
      if wait.isdigit() and int(wait) <= longest_wait:
        time.sleep(int(wait) or 1)
        continue
    break
  if response.status_code != 200:
    raise PlanningCenterProblem(_explain(response.status_code), response.status_code)
  answer = response.json()
  with _lock:
    if len(_cache) > 500:
      _cache.clear()
    _cache[wanted] = (time.monotonic() + (_pace["keep"] if _pace else CACHE_SECONDS), answer)
  return answer


def post(path: str, body: dict) -> dict:
  """POST a JSON:API body to https://api.planningcenteronline.com/<path>; Planning Center's answer as JSON. Never
  kept or tried again (it may have been taken even when no answer came). A refusal raises PlanningCenterProblem with
  the reason Planning Center gave, when it gave one."""
  app_id, secret = _credentials()
  if not (app_id and secret):
    raise PlanningCenterProblem("No Planning Center Application ID and Secret are set (Site settings, Planning Center).")
  _wait_turn()
  try:
    response = httpx.post(
      f"{API_ADDRESS}/{path.lstrip('/')}", json=body, auth=(app_id, secret),
      headers={"User-Agent": USER_AGENT, "Content-Type": "application/vnd.api+json"}, timeout=TIMEOUT_SECONDS,
    )
  except httpx.HTTPError as error:
    raise PlanningCenterProblem(f"Planning Center could not be reached ({type(error).__name__}).") from error
  if response.status_code not in (200, 201):
    raise PlanningCenterProblem(_refusal(response), response.status_code)
  try:
    return response.json()
  except ValueError:
    return {}


def delete(path: str) -> None:
  """DELETE https://api.planningcenteronline.com/<path>. Never tried again. A 404 (already gone) counts as done; any
  other refusal raises PlanningCenterProblem."""
  app_id, secret = _credentials()
  if not (app_id and secret):
    raise PlanningCenterProblem("No Planning Center Application ID and Secret are set (Site settings, Planning Center).")
  _wait_turn()
  try:
    response = httpx.delete(
      f"{API_ADDRESS}/{path.lstrip('/')}", auth=(app_id, secret), headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT_SECONDS,
    )
  except httpx.HTTPError as error:
    raise PlanningCenterProblem(f"Planning Center could not be reached ({type(error).__name__}).") from error
  if response.status_code not in (200, 202, 204, 404):
    raise PlanningCenterProblem(_refusal(response), response.status_code)


def _refusal(response) -> str:
  """Planning Center's own words for a refused POST (its JSON:API errors), else the usual explanation."""
  try:
    errors = response.json().get("errors") or []
  except (ValueError, AttributeError):
    errors = []
  words = []
  for error in errors[:5]:
    if isinstance(error, dict):
      text = str(error.get("detail") or error.get("title") or "").strip()
      # Which field it is about ("must exist" alone does not say; found 2026-12-18 on Sync Team).
      source = error.get("source") if isinstance(error.get("source"), dict) else {}
      field = str(source.get("parameter") or source.get("pointer") or "").rstrip("/").rsplit("/", 1)[-1].replace("_", " ")
      if text and field and field.lower() not in text.lower():
        text = f"{field} {text}"
      if text and text not in words:
        words.append(text[:300])
  return "; ".join(words) if words and response.status_code == 422 else _explain(response.status_code)


def _explain(status: int) -> str:
  return {
    401: "Planning Center did not accept the Application ID and Secret (check them on Site settings).",
    403: "Planning Center refused: the account that made the token cannot see that product or item.",
    404: "Planning Center has no such item (or the church does not use that product).",
    429: "Planning Center is limiting requests from this site for now; try again in a minute.",
  }.get(status, f"Planning Center answered {status}.")


def _flat(item: dict) -> dict:
  """A JSON:API item as {id, type, ...attributes, relationships: {name: id or [ids]}}."""
  relationships = {}
  for name, related in (item.get("relationships") or {}).items():
    data = (related or {}).get("data")
    if isinstance(data, list):
      relationships[name] = [each.get("id") for each in data]
    elif isinstance(data, dict):
      relationships[name] = data.get("id")
  return {"id": item.get("id"), "type": item.get("type"), **(item.get("attributes") or {}), "relationships": relationships}


def get_all(path: str, params: dict | None = None, most: int = 2000) -> tuple[list[dict], dict]:
  """Every item of a list (following its next-page links, `most` at most), flattened, and the included items by
  (type, id)."""
  items, included = [], {}
  address, query = path, {"per_page": PER_PAGE, **(params or {})}
  while address and len(items) < most:
    answer = get(address, query)
    items += [_flat(item) for item in answer.get("data") or []]
    for item in answer.get("included") or []:
      included[(item.get("type"), item.get("id"))] = _flat(item)
    address, query = (answer.get("links") or {}).get("next"), None
  return items[:most], included


def organization() -> dict:
  """The church's Planning Center organization: {id, name, ...}. Asking it checks the token."""
  return _flat(get("people/v2").get("data") or {})


# People

def _contact(person: dict, included: dict) -> dict:
  emails = [included.get(("Email", each), {}) for each in person["relationships"].get("emails") or []]
  phones = [included.get(("PhoneNumber", each), {}) for each in person["relationships"].get("phone_numbers") or []]
  primary_email = next((each for each in emails if each.get("primary")), emails[0] if emails else {})
  primary_phone = next((each for each in phones if each.get("primary")), phones[0] if phones else {})
  return {
    "id": person["id"], "first_name": person.get("first_name") or "", "last_name": person.get("last_name") or "",
    "name": person.get("name") or "", "status": person.get("status") or "",
    "email": primary_email.get("address") or "", "phone": primary_phone.get("number") or "",
  }


def people(search: str = "", most: int = 2000) -> list[dict]:
  """People with their main email address and phone; `search` keeps those whose name or address has it."""
  params = {"include": "emails,phone_numbers", "order": "last_name"}
  if search.strip():
    params["where[search_name_or_email]"] = search.strip()
  found, included = get_all("people/v2/people", params, most)
  return [_contact(person, included) for person in found]


def person(person_id: str) -> dict:
  answer = get(f"people/v2/people/{int(person_id)}", {"include": "emails,phone_numbers"})
  included = {(item.get("type"), item.get("id")): _flat(item) for item in answer.get("included") or []}
  return _contact(_flat(answer.get("data") or {}), included)


def find_by_email(address: str) -> list[dict]:
  """The people one of whose addresses is this one (any case)."""
  wanted = address.strip().lower()
  if "@" not in wanted:
    return []
  return [each for each in people(wanted, 50) if each["email"].lower() == wanted or _has_address(each["id"], wanted)]


def _has_address(person_id: str, wanted: str) -> bool:
  emails, _ = get_all(f"people/v2/people/{int(person_id)}/emails", most=20)
  return any((each.get("address") or "").lower() == wanted for each in emails)


def _name_key(name: str) -> str:
  return " ".join(name.split()).casefold()


def _digits(phone: str) -> str:
  digits = "".join(each for each in phone if each.isdigit())
  return digits[1:] if len(digits) == 11 and digits.startswith("1") else digits


def _same_record(first: dict, second: dict) -> bool:
  """Two People records that say the same: names (any case), main address (any case) and main phone (its digits)."""
  return (
    _name_key(first["first_name"]) == _name_key(second["first_name"])
    and _name_key(first["last_name"]) == _name_key(second["last_name"])
    and first["email"].strip().lower() == second["email"].strip().lower()
    and _digits(first["phone"]) == _digits(second["phone"])
  )


class NoOneByThatName(PlanningCenterProblem):
  """No one has the full name typed. `suggestions`: the people whose last name is the typed name's last name, to
  offer instead (several records that say the same count as one; each with "matches" and "can_import"), or []."""

  def __init__(self, message: str, suggestions: list[dict] | None = None):
    super().__init__(message)
    self.suggestions = suggestions or []


# The most people with one last name listed when the full name is not found.
MOST_SUGGESTIONS = 25
# The most people listed by Find for one word (a first or last name).
MOST_ONE_NAME = 50


def _one_person(found: list[dict], label: str) -> dict:
  """The person these records are (several that say the same count as one), with "matches"; raises when they differ
  or when the person has neither an email address nor a phone."""
  if any(not _same_record(found[0], each) for each in found[1:]):
    raise PlanningCenterProblem(
      f"Planning Center People has {len(found)} people named “{label}” and their records differ "
      "(email address or phone), so it is not clear which one to use. Add this person by hand, or tidy the duplicates in Planning Center."
    )
  person = found[0]
  if not person["email"] and not person["phone"]:
    raise PlanningCenterProblem(f"“{person['name'] or label}” is in Planning Center People but has no email address or phone number there, so there is nothing to import.")
  return {**person, "matches": len(found)}


def _last_name_suggestions(full_name: str) -> list[dict]:
  """When no one has the full name: everyone whose last name is the typed name's last word, or its last words
  ("Van Dyke"), first name A to Z (records that say the same count as one, with "matches"); "can_import" is false
  for someone with neither an email address nor a phone. None for a one-word name. Added 2026-12-05 at the owner's
  request, for a misspelt first name ("Pual Carrick"); first only when one person had the last name, then (the
  owner's choice the same day) all of them."""
  words = full_name.split()
  if len(words) < 2:
    return []
  endings = {_name_key(" ".join(words[start:])) for start in range(1, len(words))}
  found = [each for each in people(words[-1], 200) if _name_key(each["last_name"]) in endings]
  return _collapsed(found)[:MOST_SUGGESTIONS]


def _collapsed(found: list[dict]) -> list[dict]:
  """The people these records are: records that say the same count as one ("matches" says how many), first name
  A to Z; "can_import" is false for someone with neither an email address nor a phone."""
  kept: list[dict] = []
  for each in found:
    same = next((person for person in kept if _same_record(person, each)), None)
    if same:
      same["matches"] += 1
    else:
      kept.append({**each, "matches": 1, "can_import": bool(each["email"] or each["phone"])})
  kept.sort(key=lambda each: (_name_key(each["first_name"]), _name_key(each["last_name"]), each["email"].lower()))
  return kept


def _exact(full_name: str) -> list[dict]:
  wanted = _name_key(full_name)
  return [
    each for each in people(full_name, 200)
    if wanted in (_name_key(each["name"]), _name_key(f"{each['first_name']} {each['last_name']}"))
  ]


def find_matches(full_name: str) -> dict:
  """Site users' Find in Planning Center (added 2026-12-05 at the owner's request: the import's lookup, only shown):
  {"exact": True, "people": everyone with exactly this full name} or, when no one has it, {"exact": False,
  "people": everyone with its last name}; records that say the same count as one. One word gives {"exact":
  False, "one_name": True, "people": everyone whose first or last name it is (MOST_ONE_NAME at most), "total"}.
  Raises NoOneByThatName when no one is found."""
  label = " ".join(full_name.split())
  if not label:
    raise PlanningCenterProblem("Type the person's full name, as Planning Center has it.")
  if len(label.split()) == 1:
    # One word (the owner's request the same day, for Find only): everyone whose first or last name it is.
    wanted = _name_key(label)
    found = [each for each in people(label, 500) if wanted in (_name_key(each["first_name"]), _name_key(each["last_name"]))]
    if not found:
      raise NoOneByThatName(f"No one with the first or last name “{label}” was found in Planning Center People.")
    listed = _collapsed(found)
    return {"exact": False, "one_name": True, "people": listed[:MOST_ONE_NAME], "total": len(listed)}
  found = _exact(full_name)
  if found:
    return {"exact": True, "people": _collapsed(found)}
  suggestions = _last_name_suggestions(full_name)
  if suggestions:
    return {"exact": False, "people": suggestions}
  raise NoOneByThatName(f"No one named “{label}”, and no one with that last name, was found in Planning Center People.")


def find_by_full_name(full_name: str) -> dict:
  """The one person in People whose full name is exactly this (any case and spacing), with their main email
  address and phone (added 2026-12-05 for Site users' Import from Planning Center). Raises NoOneByThatName when
  no one has the name (with the people who have that last name as suggestions), and
  PlanningCenterProblem when several have it and their records differ (records that say the same, such as a person
  entered twice, count as one) or when the person has neither an email address nor a phone."""
  wanted = _name_key(full_name)
  label = " ".join(full_name.split())
  if not wanted:
    raise PlanningCenterProblem("Type the person's full name, as Planning Center has it.")
  found = _exact(full_name)
  if not found:
    raise NoOneByThatName(
      f"No one named “{label}” was found in Planning Center People. Check the spelling, or use the name Planning Center has for them.",
      _last_name_suggestions(full_name),
    )
  return _one_person(found, label)


# Groups

def groups(most: int = 500) -> list[dict]:
  """The church's groups: id, name, description (plain), members_count, group_type id."""
  found, _ = get_all("groups/v2/groups", {"order": "name"}, most)
  return [
    {
      "id": each["id"], "name": each.get("name") or "", "description": each.get("description") or "",
      "members_count": each.get("memberships_count") or 0, "group_type_id": each["relationships"].get("group_type"),
      "archived": bool(each.get("archived_at")),
    }
    for each in found
  ]


def group_members(group_id: str) -> list[dict]:
  """A group's members: person id, name, role (member or leader), main address and phone (as Groups shows them)."""
  found, included = get_all(f"groups/v2/groups/{int(group_id)}/memberships", {"include": "person"})
  members = []
  for membership in found:
    person_id = membership["relationships"].get("person")
    member = included.get(("Person", person_id), {})
    members.append({
      "person_id": person_id, "role": membership.get("role") or "member",
      "first_name": member.get("first_name") or "", "last_name": member.get("last_name") or "",
      "email": member.get("email_address") or "", "phone": member.get("phone_number") or "",
      "joined_at": membership.get("joined_at"),
    })
  return members


def group_member_ids(group_id: str) -> list[str]:
  """The person ids of a group's members (no other details: the sync's one request a group, planning_center_sync.
  activity)."""
  found, _ = get_all(f"groups/v2/groups/{int(group_id)}/memberships", None, 5000)
  return [str(each["relationships"]["person"]) for each in found if each["relationships"].get("person")]


def add_group_member(group_id: str, person_id: str) -> None:
  """Adds the person to the group as a plain member (POST groups/v2/groups/{id}/memberships, role member). The only
  write the group sync makes to Planning Center (planning_center_groups.sync_one_group, a group page's Sync Group
  button; the owner's rule, 2026-12-18: add members to groups, never edit or remove anything). Raises
  PlanningCenterProblem with Planning Center's reason when refused."""
  post(
    f"groups/v2/groups/{int(group_id)}/memberships",
    {
      "data": {
        "type": "Membership",
        "attributes": {"role": "member"},
        "relationships": {"person": {"data": {"type": "Person", "id": str(int(person_id))}}},
      },
    },
  )


def person_groups(person_id: str) -> list[dict]:
  """The groups a person is in (Groups uses the same person ids as People): id and name. Uses
  groups/v2/people/{id}/groups: with the site's Personal Access Token, people/{id}/memberships answers nothing for
  anyone but the token's own person (found on the live site, 2026-12-05)."""
  found, _ = get_all(f"groups/v2/people/{int(person_id)}/groups", {"order": "name"})
  return [{"id": each["id"], "name": each.get("name") or ""} for each in found if not each.get("archived_at")]


def group_events(group_id: str, since: str, most: int = 200) -> list[dict]:
  """A group's events starting at `since` (ISO, UTC) or later, soonest first: id, name, starts_at and ends_at (ISO,
  UTC), canceled, description (as Groups writes it, may be HTML) and the location's name. Asks with
  where[starts_at][gte]: Groups ignores filter=upcoming on a group's events and answers every event since the group
  began, oldest first (found on the live site, 2026-12-05). If Planning Center refuses the where (400), asks for all
  of them and the caller keeps the coming ones."""
  address = f"groups/v2/groups/{int(group_id)}/events"
  try:
    found, included = get_all(address, {"where[starts_at][gte]": since, "order": "starts_at", "include": "location"}, most)
  except PlanningCenterProblem as problem:
    if problem.status != 400:
      raise
    found, included = get_all(address, {"order": "-starts_at", "include": "location"}, most)
  return [
    {
      "id": each["id"], "name": each.get("name") or "",
      "starts_at": each.get("starts_at") or "", "ends_at": each.get("ends_at") or "",
      "canceled": bool(each.get("canceled") or each.get("canceled_at")),
      "description": each.get("description") or "",
      "location": included.get(("Location", each["relationships"].get("location")), {}).get("name") or "",
    }
    for each in found
  ]


# Services (scheduling)

def service_types() -> list[dict]:
  found, _ = get_all("services/v2/service_types", {"order": "sequence"})
  return [{"id": each["id"], "name": each.get("name") or ""} for each in found]


def upcoming_plans(service_type_id: str, most: int = 12) -> list[dict]:
  """The coming plans (services) of a service type, soonest first: id, title, dates (as Planning Center writes
  them) and sort_date (ISO)."""
  found, _ = get_all(
    f"services/v2/service_types/{int(service_type_id)}/plans", {"filter": "future", "order": "sort_date"}, most,
  )
  return [
    {"id": each["id"], "title": each.get("title") or "", "dates": each.get("dates") or "", "sort_date": each.get("sort_date")}
    for each in found
  ]


def recent_plans(service_type_id: str, past: int = 8, coming: int = 26) -> list[dict]:
  """The last `past` plans of a service type and its next `coming`, by date: id, title, dates, sort_date (Planning
  Center Songs: the files and links on the songs of plans, 2026-12-19)."""
  base = f"services/v2/service_types/{int(service_type_id)}/plans"
  earlier, _ = get_all(base, {"filter": "past", "order": "-sort_date"}, past) if past else ([], {})
  later, _ = get_all(base, {"filter": "future", "order": "sort_date"}, coming) if coming else ([], {})
  return [
    {"id": str(each["id"]), "title": each.get("title") or "", "dates": each.get("dates") or "", "sort_date": each.get("sort_date")}
    for each in list(reversed(earlier)) + later
  ]


def plan_song_items(service_type_id: str, plan_id: str) -> list[dict]:
  """The song items of a plan: id, title, song_id, arrangement_id."""
  found, _ = get_all(
    f"services/v2/service_types/{int(service_type_id)}/plans/{int(plan_id)}/items", {"per_page": 100}, 300,
  )
  items = []
  for each in found:
    if (each.get("item_type") or "") != "song":
      continue
    relationships = each.get("relationships") or {}
    items.append({
      "id": str(each["id"]), "title": each.get("title") or "",
      "song_id": str(relationships.get("song") or ""), "arrangement_id": str(relationships.get("arrangement") or ""),
    })
  return items


def item_attachments(service_type_id: str, plan_id: str, item_id: str) -> list[dict]:
  """The files and links on a plan item: id, filename, display_name, content_type, filetype, file_size, pco_type,
  linked_url, remote_link, url (for a link), downloadable."""
  found, _ = get_all(
    f"services/v2/service_types/{int(service_type_id)}/plans/{int(plan_id)}/items/{int(item_id)}/attachments", None, 200,
  )
  return [
    {
      "id": str(each["id"]), "filename": each.get("filename") or "", "display_name": each.get("display_name") or "",
      "content_type": each.get("content_type") or "", "filetype": each.get("filetype") or "",
      "file_size": each.get("file_size"), "pco_type": each.get("pco_type") or "",
      "linked_url": each.get("linked_url") or "", "remote_link": each.get("remote_link") or "",
      "downloadable": each.get("downloadable"),
    }
    for each in found
  ]


def songs(most: int = 20000) -> list[dict]:
  """Every song in Services' song library: id, title, author, ccli_number (Planning Center Songs, 2026-12-19)."""
  found, _ = get_all("services/v2/songs", {"order": "title"}, most)
  return [
    {"id": str(each["id"]), "title": each.get("title") or "", "author": each.get("author") or "",
     "ccli_number": str(each.get("ccli_number") or "")}
    for each in found
  ]


def song_arrangements(song_id: str) -> list[dict]:
  """A song's arrangements: id, name, and its own lyrics and chord chart text (empty when it has none)."""
  found, _ = get_all(f"services/v2/songs/{int(song_id)}/arrangements", None, 500)
  return [
    {"id": str(each["id"]), "name": each.get("name") or "", "lyrics": each.get("lyrics") or "",
     "chord_chart": each.get("chord_chart") or ""}
    for each in found
  ]


def arrangement(song_id: str, arrangement_id: str) -> dict:
  """One arrangement, as song_arrangements gives it."""
  item = _flat((get(f"services/v2/songs/{int(song_id)}/arrangements/{int(arrangement_id)}").get("data") or {}))
  return {"id": str(item.get("id")), "name": item.get("name") or "", "lyrics": item.get("lyrics") or "",
          "chord_chart": item.get("chord_chart") or ""}


def arrangement_attachments(song_id: str, arrangement_id: str) -> list[dict]:
  """The files and links attached to an arrangement itself, with the names of their attachment types (such as
  "Chord Chart" or "Lead Sheet"): id, filename, display_name, content_type, filetype, file_size, pco_type,
  linked_url, remote_link, url, downloadable, types."""
  return _attachments_at(f"services/v2/songs/{int(song_id)}/arrangements/{int(arrangement_id)}/attachments")


def arrangement_keys(song_id: str, arrangement_id: str) -> list[dict]:
  """An arrangement's keys (such as Bb): id and name (its name, else its starting key). Each key has attachments of
  its own (key_attachments); found 2026-12-20, when Amazing God's MP3, video, score and charts were all on its key."""
  found, _ = get_all(f"services/v2/songs/{int(song_id)}/arrangements/{int(arrangement_id)}/keys", None, 100)
  keys = []
  for each in found:
    name = (each.get("name") or "").strip() or (each.get("starting_key") or "").strip()
    keys.append({"id": str(each["id"]), "name": name})
  return keys


def key_attachments(song_id: str, arrangement_id: str, key_id: str) -> list[dict]:
  """The files and links attached to one key of an arrangement, as arrangement_attachments gives them."""
  return _attachments_at(
    f"services/v2/songs/{int(song_id)}/arrangements/{int(arrangement_id)}/keys/{int(key_id)}/attachments"
  )


def _attachments_at(path: str) -> list[dict]:
  found, included = get_all(path, {"include": "attachment_types"}, 500)
  attachments = []
  for each in found:
    type_ids = (each.get("relationships") or {}).get("attachment_types") or []
    types = [
      (included.get(("AttachmentType", type_id)) or {}).get("name") or ""
      for type_id in (type_ids if isinstance(type_ids, list) else [type_ids])
    ]
    attachments.append({
      "id": str(each["id"]), "filename": each.get("filename") or "", "display_name": each.get("display_name") or "",
      "content_type": each.get("content_type") or "", "filetype": each.get("filetype") or "",
      "file_size": each.get("file_size"), "pco_type": each.get("pco_type") or "", "linked_url": each.get("linked_url") or "",
      "remote_link": each.get("remote_link") or "", "url": each.get("url") or "",
      "downloadable": each.get("downloadable"), "types": [name for name in types if name],
    })
  return attachments


def attachment_address(attachment_id: str) -> str:
  """A short-lived address to download an attachment's file. Planning Center gives it only through POST
  services/v2/attachments/{id}/open, which records that the file was opened (an attachment activity) and changes
  nothing else. The id is a number for an uploaded file, and a word, a hyphen and a number for a chart Planning
  Center makes from the arrangement (such as "lyric_chart-21252634" or "number_chart-19439159")."""
  attachment_id = str(attachment_id or "")
  if not re.fullmatch(r"[A-Za-z0-9_]+(-[0-9]+)?", attachment_id):
    raise PlanningCenterProblem("That file has no Planning Center id the site can use.")
  answer = post(f"services/v2/attachments/{attachment_id}/open", {"data": {"type": "AttachmentActivity", "attributes": {}}})
  address = ((answer.get("data") or {}).get("attributes") or {}).get("attachment_url") or ""
  if not address.startswith("https://"):
    raise PlanningCenterProblem("Planning Center gave no address for that file.")
  return address


def teams(most: int = 1000) -> list[dict]:
  """The church's Services teams (services/v2/teams): id, name, service type id, archived. Teams are the
  Planning Center side of the site's teams (planning_center_teams.py)."""
  found, _ = get_all("services/v2/teams", {"order": "name"}, most)
  return [
    {
      "id": str(each["id"]), "name": each.get("name") or "", "service_type_id": _team_service_type(each),
      "archived": bool(each.get("archived_at")), "sequence": each.get("sequence") or 0,
      "service_type_ids": _team_service_types(each),
    }
    for each in found
  ]


def _team_service_types(team: dict) -> list[str]:
  """Every service type a team belongs to (one, or several for a shared team), for showing them beside its name."""
  relationships = team.get("relationships") or {}
  single = relationships.get("service_type")
  if single:
    return [str(single)]
  return [str(each) for each in relationships.get("service_types") or []]


def _team_service_type(team: dict) -> str | None:
  """The service type a team belongs to. A team shared by several service types (or one made in the newer
  Teams area) has no `service_type` but a list `service_types`; any of them reaches the same team positions,
  so the first is used. None when Planning Center gives neither (found 2026-12-18: Sync Team then failed with
  a Python error for every position)."""
  relationships = team.get("relationships") or {}
  single = relationships.get("service_type")
  if single:
    return str(single)
  several = relationships.get("service_types") or []
  return str(several[0]) if several else None


def team_positions(team_id: str) -> list[dict]:
  """A team's positions (services/v2/teams/{id}/team_positions): id, name, sequence."""
  found, _ = get_all(f"services/v2/teams/{int(team_id)}/team_positions", None, 1000)
  return [
    {"id": str(each["id"]), "name": each.get("name") or "", "sequence": each.get("sequence") or 0}
    for each in found
  ]


def team_position_assignments(team_id: str) -> list[tuple[str, str]]:
  """Who holds which position on a team (services/v2/teams/{id}/person_team_position_assignments): (person id,
  team position id) pairs."""
  found, _ = get_all(f"services/v2/teams/{int(team_id)}/person_team_position_assignments", None, 5000)
  pairs = []
  for each in found:
    person_id = each["relationships"].get("person")
    position_id = each["relationships"].get("team_position")
    if person_id and position_id:
      pairs.append((str(person_id), str(position_id)))
  return pairs


def team_member_ids(team_id: str) -> list[str]:
  """The person ids of a team's members (services/v2/teams/{id}/people)."""
  found, _ = get_all(f"services/v2/teams/{int(team_id)}/people", None, 5000)
  return [str(each["id"]) for each in found]


def team_leader_ids(team_id: str) -> list[str]:
  """The person ids of a team's leaders (services/v2/teams/{id}/team_leaders)."""
  found, _ = get_all(f"services/v2/teams/{int(team_id)}/team_leaders", None, 1000)
  leaders = []
  for each in found:
    person = each["relationships"].get("person") or each["relationships"].get("people")
    if isinstance(person, list):
      leaders.extend(str(one) for one in person)
    elif person:
      leaders.append(str(person))
  return leaders


def person_team_position_ids(person_id: str) -> set[str] | None:
  """The team position ids a person holds in Services (services/v2/people/{id}/person_team_position_assignments),
  every team. None when Services has no such person (404): someone in People who was never added to Services, so
  no position can be given to them. Read only."""
  try:
    found, _ = get_all(f"services/v2/people/{int(person_id)}/person_team_position_assignments", None, 2000)
  except PlanningCenterProblem as problem:
    if problem.status == 404:
      return None
    raise
  return {str(each["relationships"].get("team_position")) for each in found if each["relationships"].get("team_position")}


def add_team_position_assignment(service_type_id: str, team_position_id: str, person_id: str) -> None:
  """Gives the person the team position (POST services/v2/service_types/{st}/team_positions/{id}/
  person_team_position_assignments). The only write Sync Team makes to Planning Center (the owner's approval,
  2026-12-18: add position assignments, never change or remove anything). The body follows Planning Center's
  documentation (person_id, and the person as a relationship); not tried against the live API. Raises
  PlanningCenterProblem with Planning Center's reason when refused."""
  post(
    f"services/v2/service_types/{int(service_type_id)}/team_positions/{int(team_position_id)}/person_team_position_assignments",
    {
      "data": {
        "type": "PersonTeamPositionAssignment",
        "attributes": {"person_id": int(person_id)},
        "relationships": {"person": {"data": {"type": "Person", "id": str(int(person_id))}}},
      },
    },
  )


def plan_team_members(service_type_id: str, plan_id: str) -> list[dict]:
  """Who is scheduled on a plan: person id, name, team, position and status (confirmed, unconfirmed, declined)."""
  found, included = get_all(
    f"services/v2/service_types/{int(service_type_id)}/plans/{int(plan_id)}/team_members", {"include": "team"},
  )
  return [
    {
      "id": each["id"], "updated_at": each.get("updated_at") or "",
      "person_id": each["relationships"].get("person"), "name": each.get("name") or "",
      "team": included.get(("Team", each["relationships"].get("team")), {}).get("name") or "",
      "position": each.get("team_position_name") or "",
      "status": STATUSES.get(each.get("status") or "", each.get("status") or ""),
      "decline_reason": each.get("decline_reason") or "",
    }
    for each in found
  ]


def position_filled(service_type_id: str, plan_id: str, team_id: str, position_name: str) -> bool:
  """Whether the plan needs nobody more in that team and position (2026-12-18, the owner's request: hide a date on My
  schedule once its places are filled): someone is on the plan there, not declined (Planning Center counts the
  unconfirmed as filling a place), and the plan's needed positions (services/v2/service_types/{st}/plans/{plan}/
  needed_positions) list no place still open for it. A position nobody is on is never filled, so a team that does not
  set needed positions in Planning Center is not hidden. Read only."""
  base = f"services/v2/service_types/{int(service_type_id)}/plans/{int(plan_id)}"
  wanted = position_name.strip().lower()
  people, _ = get_all(f"{base}/team_members", None, 2000)
  on_it = any(
    str((each.get("relationships") or {}).get("team") or "") == str(team_id)
    and (each.get("team_position_name") or "").strip().lower() == wanted
    and (each.get("status") or "") != "D"
    for each in people
  )
  if not on_it:
    return False
  needed, _ = get_all(f"{base}/needed_positions", None, 500)
  return not any(
    str((each.get("relationships") or {}).get("team") or "") == str(team_id)
    and (each.get("team_position_name") or "").strip().lower() == wanted
    and int(each.get("quantity") or 0) > 0
    for each in needed
  )


def people_needed(service_type_id: str, plan_id: str) -> dict[tuple[str, str], int]:
  """How many people each team position of a plan needs in all (2026-12-19, the owner's request: tasks' expected
  occurrences follow Planning Center): those on the plan there and not declined, plus the places its needed positions
  (services/v2/service_types/{st}/plans/{plan}/needed_positions, the places still open) list. Keyed by (team id,
  position name in lower case). Read only."""
  base = f"services/v2/service_types/{int(service_type_id)}/plans/{int(plan_id)}"
  counts: dict[tuple[str, str], int] = {}
  people, _ = get_all(f"{base}/team_members", None, 2000)
  for each in people:
    team = str((each.get("relationships") or {}).get("team") or "")
    position = (each.get("team_position_name") or "").strip().lower()
    if team and position and (each.get("status") or "") != "D":
      counts[(team, position)] = counts.get((team, position), 0) + 1
  needed, _ = get_all(f"{base}/needed_positions", None, 500)
  for each in needed:
    team = str((each.get("relationships") or {}).get("team") or "")
    position = (each.get("team_position_name") or "").strip().lower()
    quantity = int(each.get("quantity") or 0)
    if team and position and quantity > 0:
      counts[(team, position)] = counts.get((team, position), 0) + quantity
  return counts


def team_service_type_ids(team_id: str) -> list[str]:
  """The service types a team belongs to (one, or several for a shared team), in Planning Center's order."""
  team = _flat(get(f"services/v2/teams/{int(team_id)}").get("data") or {})
  relationships = team.get("relationships") or {}
  single = relationships.get("service_type")
  several = relationships.get("service_types") or []
  ids = ([str(single)] if single else []) + [str(each) for each in several if str(each) != str(single)]
  return ids


def plans_on(service_type_id: str, day: str, most: int = 300) -> list[dict]:
  """The coming plans of a service type on one day (YYYY-MM-DD, the date part of sort_date, which Planning Center
  writes as the church's clock time marked Z), soonest first: id, sort_date."""
  found, _ = get_all(
    f"services/v2/service_types/{int(service_type_id)}/plans", {"filter": "future", "order": "sort_date"}, most,
  )
  return [
    {"id": str(each["id"]), "sort_date": each.get("sort_date") or ""}
    for each in found if str(each.get("sort_date") or "")[:10] == day
  ]


def plan_person_on(service_type_id: str, plan_id: str, person_id: str, team_id: str, position_name: str) -> str | None:
  """The id of the person's place on the plan in that team and position (matched by Planning Center's own ids and
  position name), or None."""
  found, _ = get_all(f"services/v2/service_types/{int(service_type_id)}/plans/{int(plan_id)}/team_members", None, 2000)
  for each in found:
    relationships = each.get("relationships") or {}
    if (str(relationships.get("person") or "") == str(person_id) and str(relationships.get("team") or "") == str(team_id)
        and (each.get("team_position_name") or "").strip().lower() == position_name.strip().lower()):
      return str(each["id"])
  return None


def add_plan_person(service_type_id: str, plan_id: str, team_id: str, person_id: str, position_name: str) -> str:
  """Schedules the person on the plan in the team and position (POST services/v2/service_types/{st}/plans/{plan}/
  team_members), confirmed and with no notification from Planning Center (the owner's choice, 2026-12-18: "By
  submitting it they are accepting it"). Answers the new PlanPerson id. A write the owner approved on 2026-12-18 for
  team sign-ups (planning_center_signups.py). The body follows Planning Center's documentation; not tried against the
  live API."""
  answer = post(
    f"services/v2/service_types/{int(service_type_id)}/plans/{int(plan_id)}/team_members",
    {
      "data": {
        "type": "PlanPerson",
        "attributes": {"status": "C", "team_position_name": position_name, "prepare_notification": False},
        "relationships": {
          "person": {"data": {"type": "Person", "id": str(int(person_id))}},
          "team": {"data": {"type": "Team", "id": str(int(team_id))}},
        },
      },
    },
  )
  return str(((answer or {}).get("data") or {}).get("id") or "")


def remove_plan_person(service_type_id: str, plan_id: str, plan_person_id: str) -> None:
  """Takes a person the site scheduled off the plan (DELETE .../plans/{plan}/team_members/{id}); gone already counts
  as done. The owner asked for it on 2026-12-18: a task removed on the site comes off the plan."""
  delete(f"services/v2/service_types/{int(service_type_id)}/plans/{int(plan_id)}/team_members/{int(plan_person_id)}")


def schedule_place(person_id: str, schedule_id: str) -> dict | None:
  """Where one item of a person's schedule stands (GET services/v2/people/{id}/schedules/{schedule}, read only):
  its service type, plan, team, position name and PlanPerson id ("" when Planning Center gives none), or None when
  Planning Center no longer has it (404)."""
  try:
    answer = get(f"services/v2/people/{int(person_id)}/schedules/{quote(str(schedule_id), safe='')}")
  except PlanningCenterProblem as problem:
    if problem.status == 404:
      return None
    raise
  item = _flat(answer.get("data") or {})
  relationships = item["relationships"]
  return {
    "service_type_id": str(relationships.get("service_type") or ""),
    "plan_id": str(relationships.get("plan") or ""),
    "team_id": str(relationships.get("team") or ""),
    "plan_person_id": str(relationships.get("plan_person") or ""),
    "position_name": item.get("team_position_name") or "",
  }


def person_schedules(person_id: str, most: int = 500) -> list[dict]:
  """A person's own Services schedule ("My Schedule" in Planning Center: every plan they are on), the coming ones,
  soonest first: schedule id, plan id, team id and team position id ("" when Planning Center gives none),
  sort_date (ISO), dates (as Planning Center writes them), service type, team, position and status (confirmed, unconfirmed, declined). Services uses the same person ids as People.
  Asks for the future ones only; if Planning Center refuses that filter (400), asks for all of them and the caller
  keeps the coming ones."""
  address = f"services/v2/people/{int(person_id)}/schedules"
  try:
    found, _ = get_all(address, {"filter": "future", "order": "sort_date"}, most)
  except PlanningCenterProblem as problem:
    if problem.status != 400:
      raise
    found, _ = get_all(address, {"order": "sort_date"}, most)
  return [
    {
      "schedule_id": each["id"],
      "plan_id": each["relationships"].get("plan") or "",
      "team_id": str(each["relationships"].get("team") or ""),
      "position_id": str(each["relationships"].get("team_position") or ""),
      "sort_date": each.get("sort_date") or "",
      "dates": each.get("dates") or each.get("short_dates") or "",
      "service_type": each.get("service_type_name") or "",
      "team": each.get("team_name") or "",
      "position": each.get("team_position_name") or "",
      "status": STATUSES.get(each.get("status") or "", each.get("status") or ""),
    }
    for each in found
  ]


# People workflows (follow-up checklists; each person put through one has a card, assigned to someone)

def workflows(most: int = 500) -> list[dict]:
  """The church's People workflows: id and name (those deleted in Planning Center are not listed)."""
  found, _ = get_all("people/v2/workflows", {"order": "name"}, most)
  return [{"id": each["id"], "name": each.get("name") or ""} for each in found if not each.get("deleted_at")]


def workflow_cards(workflow_id: str, most: int = 5000) -> list[dict]:
  """The open cards of a workflow (not completed and not removed): card id, the person it is about (id and name),
  the assignee's person id ("" when unassigned), the current step's name, stage, overdue, snooze_until,
  due_days_ago (Planning Center's calculated_due_at_in_days_ago: above 0 is overdue by that many days),
  moved_to_step_at and created_at. Every card is read and the open ones kept, as the values the stage filter
  takes are not documented."""
  found, included = get_all(
    f"people/v2/workflows/{int(workflow_id)}/cards", {"include": "current_step,person", "order": "-created_at"}, most,
  )
  cards = []
  for each in found:
    if each.get("completed_at") or each.get("removed_at") or (each.get("stage") or "") in ("completed", "removed"):
      continue
    relationships = each["relationships"]
    person = included.get(("Person", relationships.get("person")), {})
    step = included.get(("WorkflowStep", relationships.get("current_step")), {})
    name = person.get("name") or " ".join(part for part in (person.get("first_name"), person.get("last_name")) if part)
    cards.append({
      "id": each["id"],
      "person_id": str(relationships.get("person") or ""),
      "person_name": name or "",
      "assignee_id": str(relationships.get("assignee") or ""),
      "step": step.get("name") or "",
      "stage": each.get("stage") or "",
      "overdue": bool(each.get("overdue")),
      "snooze_until": each.get("snooze_until") or "",
      "due_days_ago": each.get("calculated_due_at_in_days_ago"),
      "moved_to_step_at": each.get("moved_to_step_at") or "",
      "created_at": each.get("created_at") or "",
    })
  return cards
