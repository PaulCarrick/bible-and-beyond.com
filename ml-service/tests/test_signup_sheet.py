"""Tests for the sign-up sheet PDF (signup_sheet.py) and the tasks' expected occurrences and sheet order
(admin_tasks.py, migration 074). Real database; their own @sign-up-sheet-test.example accounts, a group and tasks
owned by LEADER, all removed after."""

import base64
import json
import subprocess
import sys
from datetime import date, timedelta
from io import BytesIO
from pathlib import Path

import pytest
from pypdf import PdfReader

import admin_tasks
import member_task_requests
import scheduled_tasks
import signup_sheet
import pii
from search import connect
import pii_sql
from pdf_words import field_widgets, pdf_words

LEADER = 990501
DOMAIN = "sign-up-sheet-test.example"
TOOL = Path(__file__).resolve().parent.parent / "scripts" / "manage_tasks.py"
SUNDAY = {"description": {"text": "x"}, "repeat": "weekly", "weekdays": [6], "interval_count": 1, "first_date": "2026-11-01"}


@pytest.fixture
def setup():
  def clear():
    with connect() as connection:
      connection.execute("DELETE FROM admin_tasks WHERE owner_uid = %s", (LEADER,))
      connection.execute("DELETE FROM member_groups WHERE owner_uid = %s", (LEADER,))
      pii_sql.delete_users(connection, f"%@{DOMAIN}")

  clear()
  with connect() as connection:
    group = connection.execute(
      "INSERT INTO member_groups (name, owner_uid, owner_name) VALUES ('Fellowship', %s, 'Pastor Dan') RETURNING id", (LEADER,)
    ).fetchone()[0]
  coffee = admin_tasks.create_task({**SUNDAY, "name": "Coffee", "sheet_order": 3, "group_id": group}, LEADER, "Pastor Dan")
  baked = admin_tasks.create_task({**SUNDAY, "name": "Baked Goods", "expected_occurrences": 2, "sheet_order": 1, "group_id": group}, LEADER, "Pastor Dan")
  cleanup = admin_tasks.create_task({**SUNDAY, "name": "CleanUp", "sheet_order": 9, "group_id": group}, LEADER, "Pastor Dan")
  # The leader's tasks of no group, and a task every day, are on no sheet of this group.
  admin_tasks.create_task({**SUNDAY, "name": "Ushering"}, LEADER, "Pastor Dan")
  admin_tasks.create_task({**SUNDAY, "name": "Test Task", "weekdays": [0, 1, 2, 3, 4, 5, 6]}, LEADER, "Pastor Dan")
  with connect() as connection:
    people = []
    for first in ("Ruth", "Daniel", "Grace"):
      people.append(pii_sql.insert_user(
        connection, email=f"{first.lower()}@{DOMAIN}", password_hash="x", first_name=first, last_name="Sample",
        phone="+1 (555) 201-0000",
      ))
    for task, person, day, confirmed, note in (
      (baked, people[0], "2026-12-06", True, "cookies"), (coffee, people[1], "2026-12-06", True, ""),
      (coffee, people[2], "2026-12-06", False, "decaf"), (cleanup, people[2], "2026-12-13", True, ""),
    ):
      connection.execute(
        "INSERT INTO admin_scheduled_tasks (task_id, user_id, on_date, created_by_uid, confirmed, note_text) VALUES (%s, %s, %s, %s, %s, %s)",
        (task["id"], person, day, LEADER, confirmed, note),
      )
  yield {"group": group, "baked": baked, "coffee": coffee}
  clear()


def test_a_task_keeps_its_group(setup):
  baked = admin_tasks.get_task(setup["baked"]["id"])
  assert baked["group_id"] == setup["group"]
  # Each scheduled task carries its task's group (the Scheduled Task Report's Group filter).
  groups_of_baked = {each["group_id"] for each in scheduled_tasks.list_scheduled(LEADER) if each["task_id"] == baked["id"]}
  assert groups_of_baked == {setup["group"]}
  assert admin_tasks.update_task(baked["id"], {**SUNDAY, "name": "Baked Goods"})["group_id"] == setup["group"]
  assert admin_tasks.update_task(baked["id"], {**SUNDAY, "name": "Baked Goods", "group_id": ""})["group_id"] is None
  with pytest.raises(admin_tasks.TaskProblem, match="group was not found"):
    admin_tasks.update_task(baked["id"], {**SUNDAY, "name": "Baked Goods", "group_id": 2_000_000_000})


def test_tasks_keep_their_expected_occurrences_and_sheet_order(setup):
  baked = admin_tasks.get_task(setup["baked"]["id"])
  assert baked["expected_occurrences"] == 2 and baked["sheet_order"] == 1
  assert admin_tasks.get_task(setup["coffee"]["id"])["expected_occurrences"] == 1
  # A change without them keeps them; with them, sets them; out of range is refused.
  assert admin_tasks.update_task(baked["id"], {**SUNDAY, "name": "Baked Goods"})["expected_occurrences"] == 2
  assert admin_tasks.update_task(baked["id"], {**SUNDAY, "name": "Baked Goods", "expected_occurrences": "3"})["expected_occurrences"] == 3
  with pytest.raises(admin_tasks.TaskProblem, match="Expected occurrences"):
    admin_tasks.update_task(baked["id"], {**SUNDAY, "name": "Baked Goods", "expected_occurrences": 0})
  with pytest.raises(admin_tasks.TaskProblem, match="order"):
    admin_tasks.update_task(baked["id"], {**SUNDAY, "name": "Baked Goods", "sheet_order": 1000})


def test_a_blank_sheet_has_the_expected_rows_in_order(setup):
  with connect() as connection:
    tasks = signup_sheet._tasks(connection, setup["group"])
  dates = signup_sheet.sheet_dates(tasks, date(2026, 12, 1), date(2026, 12, 14), None)
  assert [day for day, _ in dates] == [date(2026, 12, 6), date(2026, 12, 13)]
  assert [row["task"] for row in dates[0][1]] == ["Baked Goods 1", "Baked Goods 2", "Coffee", "CleanUp"]
  assert all(set(row) == {"task"} for row in dates[0][1])


def test_a_filled_sheet_has_the_people_and_blank_rows_up_to_the_number(setup):
  with connect() as connection:
    tasks = signup_sheet._tasks(connection, setup["group"])
    people = signup_sheet._people(connection, [task["id"] for task in tasks], date(2026, 12, 1), date(2026, 12, 14))
  first = signup_sheet.sheet_dates(tasks, date(2026, 12, 1), date(2026, 12, 14), people)[0][1]
  assert [(row["task"], row.get("name")) for row in first] == [
    ("Baked Goods 1", "Ruth Sample"), ("Baked Goods 2", None),
    # Two people on a task that expects one: both get a row, numbered, the confirmed one first.
    ("Coffee 1", "Daniel Sample"), ("Coffee 2", "Grace Sample"), ("CleanUp", None),
  ]
  assert first[0]["notes"] == "cookies" and first[0]["email"] == f"ruth@{DOMAIN}" and first[3]["confirmed"] is False


def test_the_pdf_is_made_and_the_title_and_notes_are_kept(setup):
  # Not saved unless asked.
  signup_sheet.make({"group_id": setup["group"], "start": "2026-12-01", "end": "2026-12-31", "notes": {"html": "<p>This time only</p>"}})
  assert [group for group in signup_sheet.groups(LEADER) if group["id"] == setup["group"]][0]["sheet_notes_html"] == ""
  made = signup_sheet.make({"group_id": setup["group"], "start": "2026-12-01", "end": "2026-12-31", "filled": True, "save_notes": True,
                            "title": "After Church Fellowship Time", "notes": {"html": "<p><strong>Thank you!</strong> Bring food by 9:45.</p><ul><li>One</li></ul>"}})
  pdf = base64.b64decode(made["pdf"])
  assert pdf.startswith(b"%PDF") and made["dates"] == 4
  assert made["file_name"] == "After Church Fellowship Time 2026-12-01 to 2026-12-31.pdf"
  kept = [group for group in signup_sheet.groups(LEADER) if group["id"] == setup["group"]][0]
  assert "<strong>Thank you!</strong>" in kept["sheet_notes_html"]
  # Kept for this report only, and a later sheet without saving leaves them.
  with connect() as connection:
    assert connection.execute("SELECT report FROM report_notes WHERE group_id = %s", (setup["group"],)).fetchall() == [("sign_up_sheet",)]
  signup_sheet.make({"group_id": setup["group"], "start": "2026-12-01", "end": "2026-12-31", "notes": {"html": "<p>Other</p>"}})
  assert "<strong>Thank you!</strong>" in [g for g in signup_sheet.groups(LEADER) if g["id"] == setup["group"]][0]["sheet_notes_html"]
  # Without a title the sheet takes the group's Description, else its name.
  assert kept["title"] == "Fellowship"
  import groups
  groups.save_group(setup["group"], {"name": "Fellowship", "headline": "  After Church   Fellowship Time "}, LEADER, "Pastor Dan", "")
  made = signup_sheet.make({"group_id": setup["group"], "start": "2026-12-01", "end": "2026-12-31", "notes": {"html": ""}})
  assert made["title"] == "After Church Fellowship Time"
  # A change without it keeps it.
  groups.save_group(setup["group"], {"name": "Fellowship"}, LEADER, "Pastor Dan", "")
  assert [group for group in signup_sheet.groups(LEADER) if group["id"] == setup["group"]][0]["title"] == "After Church Fellowship Time"
  assert groups.get_group(setup["group"])["headline"] == "After Church Fellowship Time"
  blank = signup_sheet.make({"group_id": setup["group"], "start": "2026-12-01", "end": "2026-12-31", "filled": False, "title": "Sheet", "notes": {"html": ""}})
  # Hide emails and phones: neither column, nor anyone's address or number, is on the sheet.
  def words(made):
    return pdf_words(base64.b64decode(made["pdf"]))
  shown = words(signup_sheet.make({"group_id": setup["group"], "start": "2026-12-01", "end": "2026-12-31", "notes": {"html": ""}}))
  hidden = words(signup_sheet.make({"group_id": setup["group"], "start": "2026-12-01", "end": "2026-12-31", "hide_contact": True, "notes": {"html": ""}}))
  assert "Email" in shown and "Phone (Text)" in shown and "@" in shown
  assert "Email" not in hidden and "Phone" not in hidden and "@" not in hidden and "Notes" in hidden
  assert blank["file_name"].endswith("(blank).pdf")
  assert signup_sheet.notes_paragraphs("") == [] and len(signup_sheet.notes_paragraphs("<p>a</p><p>b</p>")) == 2


def test_a_long_filled_sheet_runs_onto_more_pages(setup):
  from pypdf import PdfReader
  from io import BytesIO

  admin_tasks.update_task(setup["coffee"]["id"], {**SUNDAY, "name": "Coffee", "expected_occurrences": 20})
  made = signup_sheet.make({"group_id": setup["group"], "start": "2026-12-01", "end": "2027-01-31", "filled": True, "title": "Long", "notes": {"html": ""}})
  assert len(PdfReader(BytesIO(base64.b64decode(made["pdf"]))).pages) >= 5


def test_the_sheet_is_landscape_unless_portrait_is_chosen(setup):
  from pypdf import PdfReader
  from io import BytesIO

  period = {"group_id": setup["group"], "start": "2026-12-01", "end": "2027-03-31", "title": "Sheet"}
  def pages(**details):
    return PdfReader(BytesIO(base64.b64decode(signup_sheet.make({**period, **details})["pdf"]))).pages

  admin_tasks.update_task(setup["coffee"]["id"], {**SUNDAY, "name": "Coffee", "expected_occurrences": 9})
  for details, size in (({}, (792, 612)), ({"orientation": "landscape"}, (792, 612)), ({"orientation": "portrait"}, (612, 792))):
    for hide_contact in (False, True):
      made = pages(**details, hide_contact=hide_contact)
      assert {(float(page.mediabox.width), float(page.mediabox.height)) for page in made} == {size}
      # Each date is whole on its page: a last row for every date heading, and nothing continued.
      for page in made:
        words = page.extract_text()
        assert words.count("Name\n") == words.count("CleanUp") and "CONTINUED" not in words
  # An address is shown whole in the narrower columns.
  portrait = base64.b64decode(signup_sheet.make({**period, "orientation": "portrait"})["pdf"])
  (address,) = {widget["/AP"]["/N"].get_object().get_data() for widget in field_widgets(portrait) if widget["/V"] == f"ruth@{DOMAIN}"}
  assert "".join(f"\\{byte:03o}" for byte in f"ruth@{DOMAIN}".encode()).encode() in address
  with pytest.raises(signup_sheet.SheetProblem, match="Portrait or Landscape"):
    pages(orientation="sideways")


@pytest.mark.parametrize("orientation", ["landscape", "portrait"])
def test_every_name_note_email_and_phone_can_be_filled_in_and_an_empty_one_prints_nothing(setup, orientation):
  def widgets(**details):
    period = {"group_id": setup["group"], "start": "2026-12-01", "end": "2026-12-14", "orientation": orientation, "notes": {"html": ""}}
    return field_widgets(base64.b64decode(signup_sheet.make({**period, **details})["pdf"]))

  blank = widgets(filled=False)
  assert len(blank) == 2 * 4 * 4  # two Sundays of four rows, each with a Name, Email, Phone and Notes
  # Across each row, in the order the owner asked for (2026-12-28), none over the next.
  assert [widget["/TU"].split(":")[0] for widget in blank[:4]] == ["Name", "Email", "Phone (Text)", "Notes"]
  assert all(left["/Rect"][2] < right["/Rect"][0] for left, right in zip(blank[:3], blank[1:4]))
  assert len({widget["/T"] for widget in blank}) == len(blank)  # the same name would copy what is typed to both
  for widget in blank:
    assert widget["/FT"] == "/Tx" and widget["/F"] == 4 and widget["/V"] == ""  # 4: what is typed prints
    # No border, background or placeholder of its own.
    assert "/MK" not in widget and "/BS" not in widget and "/DV" not in widget
    assert widget["/AP"]["/N"].get_object().get_data().split() == [b"/Tx", b"BMC", b"EMC"]
  filled = widgets()
  assert len(filled) == len(blank) + 4  # one more person signed up than expected, so one more row
  assert {"Ruth Sample", "cookies", f"ruth@{DOMAIN}"} <= {widget["/V"] for widget in filled}
  hidden = widgets(hide_contact=True)
  assert len(hidden) == len(filled) // 2 and "Ruth Sample" in {widget["/V"] for widget in hidden}


def test_a_task_hidden_from_the_sign_up_sheet_is_on_no_sheet_and_nothing_else_changes(setup):
  coffee = setup["coffee"]
  change = {**SUNDAY, "name": "Coffee"}
  assert coffee["hide_from_sign_up_sheet"] is False
  scheduled = [each for each in scheduled_tasks.list_scheduled(LEADER) if each["task_id"] == coffee["id"]]
  assert admin_tasks.update_task(coffee["id"], {**change, "hide_from_sign_up_sheet": True})["hide_from_sign_up_sheet"] is True
  # Left out of a change, it stays.
  assert admin_tasks.update_task(coffee["id"], change)["hide_from_sign_up_sheet"] is True
  period = {"group_id": setup["group"], "start": "2026-12-06", "end": "2026-12-06"}
  sheets = [base64.b64decode(signup_sheet.make({**period, "filled": filled})["pdf"]) for filled in (True, False)]
  sheets.append(signup_sheet.day_sheet(setup["group"], date(2026, 12, 6))[1])
  for sheet in sheets:
    words = pdf_words(sheet)
    assert "Baked Goods 1" in words and "CleanUp" in words
    assert "Coffee" not in words and "Daniel" not in words and "Grace" not in words
  # The people on it, and its being offered to the group's members, are as before.
  assert [each for each in scheduled_tasks.list_scheduled(LEADER) if each["task_id"] == coffee["id"]] == scheduled
  with connect() as connection:
    ruth = pii_sql.user_ids(connection, f"ruth@{DOMAIN}")[0]
    connection.execute("UPDATE member_groups SET owner_email = %s WHERE id = %s", (pii.encrypt(f"leader@{DOMAIN}"), setup["group"]))
    connection.execute("INSERT INTO group_members (group_id, user_id, stop_token) VALUES (%s, %s, 'hidden-task-test')", (setup["group"], ruth))
  assert "Coffee" in [task["name"] for task in member_task_requests.offered(ruth)["tasks"]]
  # With every task hidden the message says so; unticked, the task is back.
  with connect() as connection:
    connection.execute("UPDATE admin_tasks SET hide_from_sign_up_sheet = true WHERE group_id = %s", (setup["group"],))
  with pytest.raises(signup_sheet.SheetProblem, match="hidden from the sign-up sheet"):
    signup_sheet.make(period)
  assert admin_tasks.update_task(coffee["id"], {**change, "hide_from_sign_up_sheet": False})["hide_from_sign_up_sheet"] is False
  assert "Coffee" in pdf_words(base64.b64decode(signup_sheet.make(period)["pdf"]))


def _page_words(details):
  document = PdfReader(BytesIO(base64.b64decode(signup_sheet.make(details)["pdf"])))
  return [page.extract_text() for page in document.pages]


def test_a_page_followed_by_more_dates_says_so_and_the_pages_are_known_before(setup):
  details = {"group_id": setup["group"], "start": "2026-12-01", "end": "2027-03-31", "filled": False, "notes": {"html": ""}}
  words = _page_words(details)
  assert len(words) > 1 and signup_sheet.pages(details)["pages"] == len(words)
  assert all(signup_sheet.MORE_DATES in page for page in words[:-1]) and signup_sheet.MORE_DATES not in words[-1]
  # One page has no such line.
  assert signup_sheet.MORE_DATES not in _page_words({**details, "end": "2026-12-14"})[0]
  # Notes on a page by themselves are not more dates.
  long_notes = {"html": "<p>Bring a dish to share.</p>" * 22}
  alone = {**details, "notes": long_notes}
  told = signup_sheet.pages(alone)
  assert (told["pages"], told["notes_alone"], told["notes_left_out"], told["split_dates"]) == (len(words) + 1, True, False, [])
  assert [signup_sheet.MORE_DATES in page for page in _page_words(alone)] == [True] * (len(words) - 1) + [False, False]


def test_the_notes_are_left_off_only_when_the_sheet_is_one_page_without_them(setup):
  note = "Bring a dish to share."
  details = {"group_id": setup["group"], "start": "2026-12-01", "end": "2026-12-14", "filled": False}
  short, long = {"html": f"<p>{note}</p>"}, {"html": f"<p>{note}</p>" * 22}
  def told_and_words(**changes):
    asked = {**details, **changes}
    told, words = signup_sheet.pages(asked), _page_words(asked)
    assert told["pages"] == len(words)
    return told, words

  # It fits with them: they stay.
  told, words = told_and_words(notes=short)
  assert (told["pages"], told["notes_left_out"]) == (1, False) and note in words[0]
  # One page without them: left off, and still saved for next time.
  told, words = told_and_words(notes=long, save_notes=True)
  assert (told["pages"], told["notes_left_out"], told["notes_alone"]) == (1, True, False) and note not in words[0]
  assert note in signup_sheet.groups(LEADER)[0]["sheet_notes_html"]
  # More than one page anyway: they stay.
  told, words = told_and_words(notes=short, end="2027-03-31")
  assert told["pages"] > 1 and told["notes_left_out"] is False and note in words[-1]


def test_fit_on_one_page_never_prints_the_notes(setup):
  note = "Bring a dish to share."
  details = {"group_id": setup["group"], "start": "2026-12-01", "filled": False, "fit_one_page": True, "notes": {"html": f"<p>{note}</p>"}}
  # Where they would fit, and where the sheet needs more pages anyway.
  for end, too_long in (("2026-12-14", False), ("2027-03-31", True)):
    asked = {**details, "end": end, "save_notes": True}
    told = signup_sheet.pages(asked)
    assert told["notes_left_out"] and told["too_long_for_one_page"] is too_long and (told["pages"] > 1) is too_long
    words = _page_words(asked)
    assert len(words) == told["pages"] and not any(note in page for page in words)
  assert note in signup_sheet.groups(LEADER)[0]["sheet_notes_html"]


def test_a_date_longer_than_a_page_is_named_and_its_page_says_more_follows(setup):
  with connect() as connection:
    connection.execute("UPDATE admin_tasks SET expected_occurrences = 20 WHERE group_id = %s", (setup["group"],))
  details = {"group_id": setup["group"], "start": "2026-12-06", "end": "2026-12-06", "filled": False, "notes": {"html": ""}}
  assert signup_sheet.pages(details)["split_dates"] == ["Sunday, December 6"]
  words = _page_words(details)
  assert len(words) == 2 and signup_sheet.MORE_DATES in words[0] and signup_sheet.MORE_DATES not in words[1]


def test_fit_on_one_page_tightens_only_when_that_is_enough(setup):
  details = {"group_id": setup["group"], "start": "2026-12-01", "filled": False, "notes": {"html": ""}}
  ends = [f"{date(2026, 12, 6) + timedelta(weeks=week)}" for week in range(30)]
  usual = [signup_sheet.pages({**details, "end": end})["pages"] for end in ends]
  over = ends[usual.index(2)]
  assert signup_sheet.pages({**details, "end": over, "fit_one_page": True}) == {
    "pages": 1, "split_dates": [], "notes_left_out": False, "notes_alone": False, "notes_split": False, "too_long_for_one_page": False, "portrait_fits": False,
  }
  assert len(_page_words({**details, "end": over, "fit_one_page": True})) == 1
  # Far too long: the usual sheet, and the leader is told.
  far = {**details, "end": ends[-1]}
  told = signup_sheet.pages({**far, "fit_one_page": True})
  assert told["too_long_for_one_page"] and told["pages"] == signup_sheet.pages(far)["pages"]
  assert _page_words({**far, "fit_one_page": True}) == _page_words(far)


def test_asking_for_the_pages_keeps_no_notes(setup):
  details = {"group_id": setup["group"], "start": "2026-12-01", "end": "2026-12-14", "notes": {"html": "<p>Kept?</p>"}, "save_notes": True}
  completed = subprocess.run([sys.executable, str(TOOL), "sign-up-sheet-pages", f"--owner={LEADER}"], input=json.dumps(details), capture_output=True, text=True)
  assert json.loads(completed.stdout)["pages"] == 1
  assert [group["sheet_notes_html"] for group in signup_sheet.groups(LEADER)] == [""]


def test_refusals_and_the_tool(setup):
  with pytest.raises(signup_sheet.SheetProblem, match="not found"):
    signup_sheet.make({"group_id": setup["group"], "start": "2026-12-01", "end": "2026-12-31"}, owner_uid=LEADER + 1)
  with pytest.raises(signup_sheet.SheetProblem, match="before"):
    signup_sheet.make({"group_id": setup["group"], "start": "2026-12-31", "end": "2026-12-01"})
  with pytest.raises(signup_sheet.SheetProblem, match="a year"):
    signup_sheet.make({"group_id": setup["group"], "start": "2026-01-01", "end": "2027-06-01"})
  with connect() as connection:
    empty = connection.execute("INSERT INTO member_groups (name, owner_uid) VALUES ('Ushers', %s) RETURNING id", (LEADER,)).fetchone()[0]
  with pytest.raises(signup_sheet.SheetProblem, match="No tasks belong"):
    signup_sheet.make({"group_id": empty, "start": "2026-12-01", "end": "2026-12-31"})
  with pytest.raises(signup_sheet.SheetProblem, match="fall in that period"):
    signup_sheet.make({"group_id": setup["group"], "start": "2026-12-01", "end": "2026-12-05"})
  completed = subprocess.run(
    [sys.executable, str(TOOL), "sign-up-sheet", f"--owner={LEADER}"],
    input=json.dumps({"group_id": setup["group"], "start": "2026-12-01", "end": "2026-12-14", "filled": False, "title": "T", "notes": {"html": ""}}),
    capture_output=True, text=True,
  )
  answer = json.loads(completed.stdout)
  assert completed.returncode == 0 and base64.b64decode(answer["pdf"]).startswith(b"%PDF")
  completed = subprocess.run([sys.executable, str(TOOL), "sheet-groups", f"--owner={LEADER}"], capture_output=True, text=True)
  assert [group["name"] for group in json.loads(completed.stdout)["groups"]] == ["Fellowship", "Ushers"]
