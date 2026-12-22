"""The Prayer Chain's prayer requests from Planning Center (added 2026-12-22 at the owner's request), on the page
/prayer-chain. One way: this only reads Planning Center.

**These are private. Nothing of them is kept here**: not in the database, a file, a log, an email, a text, a
notification, the search or an AI. They are read from Planning Center each time the page is opened (planning_center.get
keeps an answer in memory for a minute), so a request changed or removed there is changed or removed here.

**Who may see them** (the owner's rule; _check): only a logged-in member for whom **all four** are true, never just some:
  1. the account's own prayer flag is on (users.see_private_prayers, set by an administrator on Site users),
  2. the account is open and connected to a person of the church's organization in Planning Center,
  3. that person is active there, and
  4. "Subscribed" is Yes on the Prayer Chain tab of that person's profile.
Nobody else, whatever their role: not administrators, leaders, pastors or whoever wrote the request. It is asked of
Planning Center at every view, and **anything that cannot be confirmed is a no** ("better to have a false negative").

**Only the regular Prayer Chain requests**: the notes of one note category. Planning Center files the requests for
"Pastors, Elders, & Deacons" and "Pastors Only" in categories of their own, which are never asked for, and a note
that does not name the Prayer Chain's category is dropped. The two ids are the church's own and are written here, not
set on a page, so that no one can point this at another category by mistake."""

import html

import planning_center
import planning_center_login
from search import connect

# The note category "Prayer Requests", filled by the "Prayer Request - Prayer Chain" question of the People form.
PRAYER_CHAIN_CATEGORY_ID = "10050"
# The yes/no profile field "Subscribed" on the Prayer Chain tab (other tabs have a "Subscribed" of their own).
SUBSCRIBED_FIELD_ID = "745416"

NOT_ALLOWED = "Only members of the Prayer Chain can see these requests."
NOT_CONFIRMED = "We could not confirm with Planning Center that you are on the Prayer Chain, so nothing is shown. Please try again later."


class PrayerProblem(Exception):
  """The requests are not shown; the text is fit for the page. status: the HTTP status to answer with."""

  def __init__(self, message: str, status: int):
    super().__init__(message)
    self.status = status


def _connected_person(user_id: int) -> tuple[str, str] | None:
  """The Planning Center person and organization of an open account whose prayer flag is on, else None."""
  with connect() as connection:
    row = connection.execute(
      """SELECT planning_center_person_id, planning_center_org_id FROM users
      WHERE id = %s AND see_private_prayers AND login AND disabled_at IS NULL
        AND planning_center_person_id IS NOT NULL AND planning_center_org_id IS NOT NULL""",
      (user_id,),
    ).fetchone()
  return (str(row[0]), str(row[1])) if row else None


def _is_subscribed(person_id: str) -> bool:
  """Whether the person's "Subscribed" on the Prayer Chain tab is Yes. Each row's own field and person are checked
  too, in case Planning Center ever ignores the filter."""
  rows, _ = planning_center.get_all("people/v2/field_data", {"where[field_definition_id]": SUBSCRIBED_FIELD_ID})
  values = [
    str(row.get("value") or "").strip().lower() for row in rows
    if row["relationships"].get("field_definition") == SUBSCRIBED_FIELD_ID
    and row["relationships"].get("customizable") == person_id
  ]
  return bool(values) and all(value == "true" for value in values)


def _check(user_id: int) -> None:
  """Raises PrayerProblem unless the member may see the requests now. The account is looked at first, so nothing is
  asked of Planning Center for anyone whose flag is off."""
  if not planning_center.is_configured():
    raise PrayerProblem(NOT_ALLOWED, 403)
  connected = _connected_person(user_id)
  if not connected:
    raise PrayerProblem(NOT_ALLOWED, 403)
  person_id, organization_id = connected
  church_id = planning_center_login._church_id()
  if not church_id:
    raise PrayerProblem(NOT_CONFIRMED, 503)
  if organization_id != church_id:
    raise PrayerProblem(NOT_ALLOWED, 403)
  try:
    person = planning_center.person(person_id)
    is_allowed = person["id"] == person_id and person["status"] == "active" and _is_subscribed(person_id)
  except planning_center.PlanningCenterProblem as problem:
    raise PrayerProblem(NOT_CONFIRMED, 503) from problem
  if not is_allowed:
    raise PrayerProblem(NOT_ALLOWED, 403)


def may_see(user_id: int) -> bool:
  """Whether to offer the page to the member (its sidebar entry). The page checks again."""
  try:
    _check(user_id)
  except PrayerProblem:
    return False
  return True


def requests(user_id: int) -> list[dict]:
  """The Prayer Chain's requests, newest first, for a member who may see them: {"id", "name" (the person whose
  Planning Center profile it is on), "text", "date"}."""
  _check(user_id)
  try:
    notes, included = planning_center.get_all(
      "people/v2/notes", {"where[note_category_id]": PRAYER_CHAIN_CATEGORY_ID, "include": "person"},
    )
  except planning_center.PlanningCenterProblem as problem:
    raise PrayerProblem("Planning Center did not answer, so the requests cannot be shown. Please try again later.", 503) from problem
  found = []
  for note in notes:
    if str(note.get("note_category_id") or "") != PRAYER_CHAIN_CATEGORY_ID:
      continue
    text = html.unescape(note.get("note") or "").strip()
    if not text:
      continue
    person_id = str(note.get("person_id") or note["relationships"].get("person") or "")
    found.append({
      "id": note["id"], "name": included.get(("Person", person_id), {}).get("name") or "", "text": text,
      "date": note.get("display_date") or note.get("created_at") or "",
    })
  return sorted(found, key=lambda request: request["date"], reverse=True)
