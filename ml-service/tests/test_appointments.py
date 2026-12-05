"""Tests for the members' scheduler (appointments.py): inviting members by name and groups one is in, required and
optional, answers on the page and through the no-login links (a GET never answers), proposals the organizer accepts
or declines, cancelling, and reminders. Mail is faked; real tables, their own @appointments-test.example accounts."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import accounts
import appointments
from main import app
from search import connect
import pii_sql

PASSWORD = "correct horse battery"
DOMAIN = "appointments-test.example"
client = TestClient(app)
SETTINGS = {"smtp_host": "x", "smtp_port": 25, "from_address": "site@example.test", "to_address": "o@example.test", "subject": "s"}
ZONE = "America/Chicago"


@pytest.fixture(autouse=True)
def mailbox(monkeypatch, tmp_path):
  sent = []
  monkeypatch.setattr(accounts, "send_plain_message", lambda address, subject, text: None)
  monkeypatch.setattr(appointments, "load_mail_settings", lambda: SETTINGS)
  monkeypatch.setattr(appointments, "send_email", lambda settings, email, recipients=None: sent.append(email))
  monkeypatch.setattr(appointments, "PAUSE_SECONDS", 0)
  monkeypatch.setenv("PUBLIC_API_URL", "https://example.test/api")
  monkeypatch.setenv("APPOINTMENT_FILES_FOLDER", str(tmp_path / "appointment-files"))

  def clear():
    with connect() as connection:
      connection.execute("DELETE FROM member_groups WHERE name LIKE 'Appointments test %'")
      pii_sql.delete_users(connection, f"%@{DOMAIN}")

  clear()
  client.cookies.clear()
  yield sent
  clear()


def sign_up(name, confirmed=True, last_name="Test"):
  client.cookies.clear()
  response = client.post(
    "/account/register",
    json={"email": f"{name}@{DOMAIN}", "password": PASSWORD, "password_confirmation": PASSWORD, "first_name": name.title(), "last_name": last_name},
  )
  user_id = response.json()["user"]["id"]
  if confirmed:
    with connect() as connection:
      connection.execute("UPDATE users SET email_verified_at = now() WHERE id = %s", (user_id,))
  return user_id


def log_in(name):
  client.cookies.clear()
  assert client.post("/account/login", json={"email": f"{name}@{DOMAIN}", "password": PASSWORD}).status_code == 200


def make_group(name, user_ids):
  with connect() as connection:
    group_id = connection.execute(
      "INSERT INTO member_groups (name, owner_uid, owner_name) VALUES (%s, 9999, 'Leader') RETURNING id", (f"Appointments test {name}",)
    ).fetchone()[0]
    for user_id in user_ids:
      connection.execute(
        "INSERT INTO group_members (group_id, user_id, stop_token) VALUES (%s, %s, %s)", (group_id, user_id, f"appt-{group_id}-{user_id}")
      )
  return group_id


def soon(days=3):
  day = (datetime.now(timezone.utc) + timedelta(days=days)).date()
  return {"date": day.isoformat(), "time": "09:30", "timezone": ZONE}


def new_appointment(people=(), groups=(), **more):
  return client.post("/appointments", json={
    "title": "Coffee", "duration_minutes": 60, **soon(), "people": list(people), "groups": list(groups), **more,
  })


def body(email):
  """The words of an email (its plain-text part; the invitations also carry files)."""
  return email.get_body(("plain",)).get_content()


def addressed_to(sent, name):
  return [email for email in sent if email["To"] == f"{name}@{DOMAIN}"]


def token_of(user_id):
  with connect() as connection:
    return connection.execute("SELECT token FROM appointment_invitations WHERE user_id = %s", (user_id,)).fetchone()[0]


def test_members_and_groups_are_invited_and_told(mailbox):
  ruth = sign_up("ruth")
  sam = sign_up("sam")
  closed = sign_up("closed")
  unconfirmed = sign_up("new", confirmed=False)
  paul = sign_up("paul")
  with connect() as connection:
    connection.execute("UPDATE users SET disabled_at = now() WHERE id = %s", (closed,))
  group = make_group("Deacons", [paul, sam, closed, unconfirmed])
  sign_up("stranger")
  outside = make_group("Others", [ruth])
  log_in("paul")
  listed = client.get("/appointments").json()
  assert {"id": ruth, "name": "Ruth Test"} in listed["people"]
  assert all(person["id"] not in (paul, closed) for person in listed["people"])
  assert all("@" not in person["name"] for person in listed["people"])
  assert [each["name"] for each in listed["groups"]] == ["Appointments test Deacons"] and listed["groups"][0]["member_count"] == 2
  assert listed["groups"][0]["members"] == sorted([{"id": sam, "name": "Sam Test"}, {"id": unconfirmed, "name": "New Test"}], key=lambda each: each["name"])
  # A group one is not in is refused; so is nobody at all, and a time that has passed.
  assert new_appointment(groups=[{"id": outside, "required": True}]).status_code == 422
  assert new_appointment().status_code == 422
  assert new_appointment(people=[{"id": ruth}], date="2020-01-01").status_code == 422
  made = new_appointment(people=[{"id": ruth, "required": False}], groups=[{"id": group, "required": True}], reminder_minutes=60,
                         note={"html": "<p>Bring <strong>cups</strong><script>x()</script></p>"})
  assert made.status_code == 200, made.text
  appointment = made.json()["organized"][0]
  assert appointment["note_html"] == "<p>Bring <strong>cups</strong></p>" and appointment["reminder"] == "1 hour before"
  invited = {each["name"]: each for each in appointment["invitations"]}
  assert set(invited) == {"Ruth Test", "Sam Test", "New Test"}  # never the closed account, never the organizer
  assert invited["Ruth Test"]["required"] is False and invited["Sam Test"]["group"] == "Appointments test Deacons"
  # Told by email, only to confirmed addresses; the links answer through the API, the reschedule one opens the page.
  ruths = addressed_to(mailbox, "ruth")
  assert len(ruths) == 1 and "You are optional." in body(ruths[0])
  assert f"https://example.test/api/appointment-answer?token={token_of(ruth)}&answer=confirm" in body(ruths[0])
  assert f"appointment-answer?token={token_of(ruth)}&answer=reschedule" in body(ruths[0])
  assert addressed_to(mailbox, "new") == []
  # The organizer gets one copy: who it went to and how, with no answer links.
  copies = addressed_to(mailbox, "paul")
  assert len(copies) == 1 and copies[0]["Subject"] == "Paul Test invited you: Coffee"
  copy = body(copies[0])
  assert "This is your copy, as it went to 3 people" in copy and "Paul Test invited you to “Coffee”" in copy and "Google Calendar:" in copy and "Ruth Test (optional): Told by email." in copy and "New Test (required): Not told" in copy
  # Its links are real and open the same pages, through the organizer's own code, but answer for nobody.
  with connect() as connection:
    organizer_token = connection.execute("SELECT organizer_token FROM appointments WHERE title = 'Coffee'").fetchone()[0]
  assert f"Confirm: https://example.test/api/appointment-answer?token={organizer_token}&answer=confirm" in copy
  client.cookies.clear()
  assert "Confirm: I will come" in client.get(f"/appointment-answer?token={organizer_token}&answer=confirm").text
  assert 'name="date"' in client.get(f"/appointment-answer?token={organizer_token}&answer=reschedule").text
  before = len(mailbox)
  for answer in ("confirm", "decline", "reschedule"):
    assert "nothing was answered" in client.post(f"/appointment-answer?token={organizer_token}&answer={answer}", data=soon(5)).text
  assert len(mailbox) == before
  with connect() as connection:
    assert connection.execute("SELECT count(*) FROM appointment_invitations i JOIN appointments a ON a.id = i.appointment_id WHERE a.title = 'Coffee' AND i.status <> 'waiting'").fetchone()[0] == 0
    assert connection.execute("SELECT count(*) FROM appointment_proposals p JOIN appointments a ON a.id = p.appointment_id WHERE a.title = 'Coffee'").fetchone()[0] == 0
  assert "BEGIN:VCALENDAR" in client.get(f"/appointment-calendar?token={organizer_token}").text
  log_in("paul")
  reloaded = {each["name"]: each for each in client.get("/appointments").json()["organized"][0]["invitations"]}
  assert reloaded["Ruth Test"]["notice"] == "Told by email."
  assert reloaded["New Test"]["notice"].startswith("Not told")
  # Ruth sees the invitation with the others' names (never addresses) and no delivery notes.
  log_in("ruth")
  mine = client.get("/appointments").json()["invited"][0]
  assert mine["my_invitation"]["required"] is False and mine["organizer"] == "Paul Test"
  assert all("notice" not in each for each in mine["invitations"])


def test_a_link_shows_a_page_and_only_its_button_answers(mailbox):
  ruth = sign_up("ruth")
  sign_up("paul")
  log_in("paul")
  new_appointment(people=[{"id": ruth}])
  token = token_of(ruth)
  client.cookies.clear()
  # Opening the link (as a mail scanner would) changes nothing.
  page = client.get(f"/appointment-answer?token={token}&answer=confirm")
  assert page.status_code == 200 and "Confirm: I will come" in page.text and "Decline: I cannot come" not in page.text
  assert page.headers["cache-control"] == "no-store" and page.headers["referrer-policy"] == "no-referrer"
  with connect() as connection:
    assert connection.execute("SELECT status FROM appointment_invitations WHERE token = %s", (token,)).fetchone()[0] == "waiting"
  before = len(mailbox)
  done = client.post(f"/appointment-answer?token={token}&answer=confirm")
  assert done.status_code == 200 and "You confirmed" in done.text
  told = mailbox[before:]
  assert [email["To"] for email in told] == [f"paul@{DOMAIN}"] and "Ruth Test confirmed" in told[0]["Subject"]
  # The same answer again tells nobody; a change does.
  client.post(f"/appointment-answer?token={token}&answer=confirm")
  assert len(mailbox) == before + 1
  client.post(f"/appointment-answer?token={token}&answer=decline")
  assert "Ruth Test declined" in mailbox[-1]["Subject"]
  # A bad token is a page that says so; the page is escaped.
  bad = client.get("/appointment-answer?token=nothing")
  assert bad.status_code == 404 and "not valid" in bad.text


def test_the_links_work_while_login_is_required(mailbox, monkeypatch):
  ruth = sign_up("ruth")
  sign_up("paul")
  log_in("paul")
  new_appointment(people=[{"id": ruth}], title="<b>Tea</b>")
  import main
  monkeypatch.setattr(main, "login_is_required", lambda: True)
  client.cookies.clear()
  page = client.get(f"/appointment-answer?token={token_of(ruth)}")
  assert page.status_code == 200 and "&lt;b&gt;Tea&lt;/b&gt;" in page.text and "<b>Tea</b>" not in page.text
  assert client.get("/appointments").status_code == 401


def test_a_proposed_time_is_accepted_by_the_organizer_and_everyone_is_asked_again(mailbox):
  ruth = sign_up("ruth")
  sam = sign_up("sam")
  sign_up("paul")
  log_in("paul")
  new_appointment(people=[{"id": ruth}, {"id": sam, "required": False}])
  log_in("sam")
  sam_invitation = client.get("/appointments").json()["invited"][0]["my_invitation"]["id"]
  assert client.put(f"/appointment-invitations/{sam_invitation}", json={"confirm": True}).status_code == 200
  log_in("ruth")
  invitation = client.get("/appointments").json()["invited"][0]["my_invitation"]["id"]
  # Another member cannot answer or propose for Ruth.
  log_in("sam")
  assert client.post(f"/appointment-invitations/{invitation}/proposals", json={**soon(5)}).status_code == 404
  log_in("ruth")
  before = len(mailbox)
  proposed = client.post(f"/appointment-invitations/{invitation}/proposals", json={**soon(5), "time": "14:00", "message": "Afternoon is better"})
  assert proposed.status_code == 200 and proposed.json()["invited"][0]["my_proposals"][0]["message"] == "Afternoon is better"
  to_paul = mailbox[before:]
  assert [email["To"] for email in to_paul] == [f"paul@{DOMAIN}"] and "Afternoon is better" in body(to_paul[0])
  with connect() as connection:
    proposal_token = connection.execute("SELECT token FROM appointment_proposals WHERE invitation_id = %s", (invitation,)).fetchone()[0]
  assert f"appointment-proposal?token={proposal_token}&answer=accept" in body(to_paul[0])
  client.cookies.clear()
  assert "Accept: move it to this time" in client.get(f"/appointment-proposal?token={proposal_token}&answer=accept").text
  before = len(mailbox)
  accepted = client.post(f"/appointment-proposal?token={proposal_token}&answer=accept")
  assert accepted.status_code == 200 and "moved" in accepted.text
  # Ruth is told it was accepted (and is confirmed); Sam, who had confirmed the old time, is asked again.
  assert {email["To"] for email in mailbox[before:]} == {f"ruth@{DOMAIN}", f"sam@{DOMAIN}", f"paul@{DOMAIN}"}
  assert any(email["Subject"] == "New time: Coffee" and "as it went to 1 person." in body(email) for email in addressed_to(mailbox[before:], "paul"))
  assert any(email["Subject"] == "New time: Coffee" for email in addressed_to(mailbox[before:], "sam"))
  log_in("paul")
  appointment = client.get("/appointments").json()["organized"][0]
  assert "2:00 PM" in appointment["when"] and appointment["proposals"] == []
  statuses = {each["name"]: each["status"] for each in appointment["invitations"]}
  assert statuses == {"Ruth Test": "confirmed", "Sam Test": "waiting"}
  # The link cannot be used twice.
  client.cookies.clear()
  assert client.post(f"/appointment-proposal?token={proposal_token}&answer=decline").status_code == 409


def test_cancelling_tells_everyone_who_had_not_declined(mailbox):
  ruth = sign_up("ruth")
  sam = sign_up("sam")
  sign_up("paul")
  log_in("paul")
  appointment_id = new_appointment(people=[{"id": ruth}, {"id": sam}]).json()["id"]
  client.cookies.clear()
  client.post(f"/appointment-answer?token={token_of(sam)}&answer=decline")
  log_in("ruth")
  assert client.delete(f"/appointments/{appointment_id}").status_code == 404  # only the organizer
  log_in("paul")
  before = len(mailbox)
  listed = client.delete(f"/appointments/{appointment_id}")
  assert listed.status_code == 200 and listed.json()["organized"][0]["cancelled"] is True
  assert [email["To"] for email in mailbox[before:]] == [f"ruth@{DOMAIN}"]
  client.cookies.clear()
  assert client.post(f"/appointment-answer?token={token_of(ruth)}&answer=confirm").status_code == 409


def test_the_reminder_goes_once_to_the_organizer_and_those_who_did_not_decline(mailbox):
  ruth = sign_up("ruth")
  sam = sign_up("sam")
  sign_up("paul")
  log_in("paul")
  appointment_id = new_appointment(people=[{"id": ruth}, {"id": sam}], reminder_minutes=1440).json()["id"]
  client.cookies.clear()
  client.post(f"/appointment-answer?token={token_of(sam)}&answer=decline")
  with connect() as connection:
    starts_at = connection.execute("SELECT starts_at FROM appointments WHERE id = %s", (appointment_id,)).fetchone()[0]
  before = len(mailbox)
  assert appointments.send_due(starts_at - timedelta(days=2))["sent"] == 0
  result = appointments.send_due(starts_at - timedelta(hours=23))
  assert result["sent"] == 2
  reminders = mailbox[before:]
  assert {email["To"] for email in reminders} == {f"paul@{DOMAIN}", f"ruth@{DOMAIN}"}
  assert "You have not answered yet." in body(addressed_to(reminders, "ruth")[0])
  assert appointments.send_due(starts_at - timedelta(hours=22))["sent"] == 0


def test_a_reminder_already_due_when_made_is_not_sent(mailbox):
  ruth = sign_up("ruth")
  sign_up("paul")
  log_in("paul")
  tomorrow = soon(1)
  appointment_id = new_appointment(people=[{"id": ruth}], reminder_minutes=10080, **tomorrow).json()["id"]
  before = len(mailbox)
  assert appointments.send_due()["skipped"] >= 1
  assert len(mailbox) == before
  with connect() as connection:
    assert connection.execute("SELECT reminder_sent_at IS NOT NULL FROM appointments WHERE id = %s", (appointment_id,)).fetchone()[0]


def test_logged_out_visitors_get_nothing():
  client.cookies.clear()
  assert client.get("/appointments").status_code == 401
  assert client.post("/appointments", json={}).status_code == 401


def test_an_email_never_holds_another_members_address(mailbox):
  ruth = sign_up("ruth")
  sign_up("paul")
  log_in("paul")
  new_appointment(people=[{"id": ruth}])
  for email in mailbox:
    assert f"paul@{DOMAIN}" not in body(email)


def test_a_busy_required_person_blocks_and_a_busy_optional_one_only_warns(mailbox):
  import admin_tasks
  ruth = sign_up("ruth")
  sam = sign_up("sam")
  sign_up("paul")
  log_in("ruth")
  # Ruth already meets Sam at 9:30 for an hour, three days on.
  new_appointment(people=[{"id": sam}], title="Bible study")
  log_in("paul")
  when = soon()

  def check(**more):
    return client.post("/appointments/availability", json={"duration_minutes": 60, **when, **more}).json()

  found = check(people=[{"id": ruth}], time="10:00")
  assert found["busy"] == [{"name": "Ruth Test", "required": True, "reasons": ["has another appointment then"]}]
  assert "Ruth Test has another appointment then" in found["blocked"] and "Bible study" not in str(found)
  refused = new_appointment(people=[{"id": ruth}], time="10:00")
  assert refused.status_code == 409 and "Ruth Test" in refused.json()["detail"]
  # Optional: a warning only, and the appointment can be made.
  found = check(people=[{"id": ruth, "required": False}], time="10:00")
  assert found["busy"][0]["required"] is False and found["blocked"] == ""
  assert new_appointment(people=[{"id": ruth, "required": False}], time="10:00", title="Lunch").status_code == 200
  # Starting as the other ends is free; a decline frees Sam.
  assert check(people=[{"id": sam}], time="11:00")["busy"] == []
  client.cookies.clear()
  client.post(f"/appointment-answer?token={token_of(sam)}&answer=decline")
  log_in("paul")
  assert check(people=[{"id": sam}], time="09:00")["busy"] == []
  # A scheduled task that day counts for the whole day; the organizer counts as required.
  task = admin_tasks.create_task({"name": "Greeter", "description": {"text": "x"}, "repeat": "weekly", "weekdays": [0, 1, 2, 3, 4, 5, 6],
                                  "interval_count": 1, "first_date": "2026-11-01"}, 990499, "Leader")
  try:
    paul = client.get("/account/me").json()["user"]["id"]
    with connect() as connection:
      connection.execute(
        "INSERT INTO admin_scheduled_tasks (task_id, user_id, on_date, created_by_uid, created_by_name) VALUES (%s, %s, %s, 0, 'x')",
        (task["id"], paul, when["date"]),
      )
    found = check(people=[{"id": sam}], time="18:00")
    assert found["busy"] == [{"name": "You", "required": True, "reasons": ["has a scheduled task that day"]}] and found["blocked"]
  finally:
    with connect() as connection:
      connection.execute("DELETE FROM admin_tasks WHERE owner_uid = 990499")
  # A time not chosen yet is no error, just nothing to say.
  assert check(people=[{"id": ruth}], date="")["problem"] == "Choose a date."


def test_group_members_are_chosen_one_by_one(mailbox):
  ruth = sign_up("ruth")
  sam = sign_up("sam")
  tom = sign_up("tom")
  paul = sign_up("paul")
  group = make_group("Choir", [paul, ruth, sam, tom])
  log_in("paul")
  # Ruth required, Sam optional, Tom left out; someone not in the group is ignored.
  made = new_appointment(groups=[{"id": group, "required": True, "members": [
    {"id": ruth, "required": True}, {"id": sam, "required": False}, {"id": 999999999, "required": True}]}])
  assert made.status_code == 200, made.text
  invited = {each["name"]: (each["required"], each["group"]) for each in made.json()["organized"][0]["invitations"]}
  assert invited == {"Ruth Test": (True, "Appointments test Choir"), "Sam Test": (False, "Appointments test Choir")}
  assert addressed_to(mailbox, "tom") == []
  # Leaving every member out is nobody to invite.
  assert new_appointment(groups=[{"id": group, "members": []}], title="Empty").status_code == 422


def test_a_new_time_can_be_proposed_from_the_link_without_a_login(mailbox, monkeypatch):
  ruth = sign_up("ruth")
  sign_up("paul")
  log_in("paul")
  new_appointment(people=[{"id": ruth}])
  token = token_of(ruth)
  import main
  monkeypatch.setattr(main, "login_is_required", lambda: True)
  client.cookies.clear()
  link = f"/appointment-answer?token={token}&answer=reschedule"
  # Opening the form changes nothing.
  form = client.get(link)
  assert form.status_code == 200 and 'name="date"' in form.text and "America/Chicago" in form.text
  with connect() as connection:
    assert connection.execute(
      "SELECT count(*) FROM appointment_proposals p JOIN appointment_invitations i ON i.id = p.invitation_id WHERE i.token = %s", (token,)
    ).fetchone()[0] == 0
  # A time that has passed shows the form again with the words kept.
  again = client.post(link, data={"date": "2020-01-01", "time": "09:00", "timezone": ZONE, "message": "Later please"})
  assert again.status_code == 200 and "has not passed yet" in again.text and "Later please" in again.text
  before = len(mailbox)
  sent = client.post(link, data={**soon(4), "message": "<b>Thursday</b> is better"})
  assert sent.status_code == 200 and "Your proposal was sent" in sent.text
  to_paul = mailbox[before:]
  assert [email["To"] for email in to_paul] == [f"paul@{DOMAIN}"] and "<b>Thursday</b> is better" in body(to_paul[0])
  # At most five a day for one invitation; each replaces the one before.
  for _ in range(4):
    client.post(link, data=soon(5))
  refused = client.post(link, data=soon(6))
  assert "the most for one day" in refused.text
  with connect() as connection:
    waiting = connection.execute(
      "SELECT count(*) FROM appointment_proposals p JOIN appointment_invitations i ON i.id = p.invitation_id WHERE i.token = %s AND p.status = 'waiting'",
      (token,),
    ).fetchone()[0]
  assert waiting == 1
  # A bad token proposes nothing.
  assert client.post("/appointment-answer?token=nothing&answer=reschedule", data=soon()).status_code == 404


PDF = b"%PDF-1.4\n" + b"x" * 1_500_000  # sent in two parts


def upload(data, name):
  first = client.post(f"/appointment-uploads?part=0", content=data[:appointments.UPLOAD_PART_BYTES])
  assert first.status_code == 200, first.text
  key = first.json()["upload"]
  part = 1
  for start in range(appointments.UPLOAD_PART_BYTES, len(data), appointments.UPLOAD_PART_BYTES):
    assert client.post(f"/appointment-uploads?upload={key}&part={part}", content=data[start:start + appointments.UPLOAD_PART_BYTES]).status_code == 200
    part += 1
  return {"upload": key, "name": name}


def test_files_are_attached_to_the_invitations_and_only_the_invited_can_open_them(mailbox):
  ruth = sign_up("ruth")
  sign_up("stranger")
  sign_up("paul")
  client.cookies.clear()
  assert client.post("/appointment-uploads?part=0", content=b"x").status_code == 401
  log_in("paul")
  # A file that is not what its name says is refused, and so is a part that is too large.
  fake = upload(b"not a pdf at all", "agenda.pdf")
  refused = new_appointment(people=[{"id": ruth}], files=[fake])
  assert refused.status_code == 422 and "not really a PDF" in refused.json()["detail"]
  assert client.post("/appointment-uploads?part=0", content=b"x" * (appointments.UPLOAD_PART_BYTES + 1)).status_code == 413
  made = new_appointment(people=[{"id": ruth}], files=[upload(PDF, "Agenda for Sunday.pdf")])
  assert made.status_code == 200, made.text
  appointment = made.json()["organized"][0]
  assert appointment["files"] == [{"id": appointment["files"][0]["id"], "name": "Agenda for Sunday.pdf", "media_type": "application/pdf", "size": len(PDF)}]
  file_id = appointment["files"][0]["id"]
  # Ruth's invitation email carries it; her link page lists it; the link opens it with no login.
  invitation = addressed_to(mailbox, "ruth")[0]
  attachment = next(invitation.iter_attachments())
  assert attachment.get_filename() == "Agenda for Sunday.pdf" and attachment.get_content() == PDF
  assert "Attached: Agenda for Sunday.pdf" in invitation.get_body(("plain",)).get_content()
  # The organizer's copy carries the same files (it once had only the calendar file).
  copy = addressed_to(mailbox, "paul")[0]
  assert sorted(part.get_filename() for part in copy.iter_attachments()) == ["Agenda for Sunday.pdf", "appointment.ics"]
  token = token_of(ruth)
  client.cookies.clear()
  assert f"appointment-file?token={token}&amp;file={file_id}" in client.get(f"/appointment-answer?token={token}").text
  by_link = client.get(f"/appointment-file?token={token}&file={file_id}")
  assert by_link.status_code == 200 and by_link.content == PDF and "attachment" in by_link.headers["content-disposition"]
  assert client.get(f"/appointment-file?token=nothing&file={file_id}").status_code == 404
  # On the page: the organizer and Ruth may open it; someone else may not.
  address = f"/appointments/{appointment['id']}/files/{file_id}"
  log_in("ruth")
  assert client.get(address).content == PDF
  log_in("stranger")
  assert client.get(address).status_code == 404
  # A month after the appointment, the file is deleted.
  with connect() as connection:
    starts_at = connection.execute("SELECT starts_at FROM appointments WHERE id = %s", (appointment["id"],)).fetchone()[0]
  appointments.remove_old_files(starts_at + timedelta(days=31))
  log_in("paul")
  assert client.get(address).status_code == 404


def test_the_messages_and_pages_offer_the_appointment_for_a_calendar(mailbox):
  ruth = sign_up("ruth")
  sign_up("stranger")
  sign_up("paul")
  log_in("paul")
  made = new_appointment(people=[{"id": ruth}], title="Coffee, and talk").json()["organized"][0]
  assert made["calendar"]["google"].startswith("https://calendar.google.com/calendar/render?action=TEMPLATE&text=Coffee%2C+and+talk")
  assert "outlook.live.com" in made["calendar"]["outlook"]
  # The invitation (and the organizer's copy) carry the links and an appointment.ics.
  for name in ("ruth", "paul"):
    email = addressed_to(mailbox, name)[0]
    calendar = next(part for part in email.iter_attachments() if part.get_filename() == "appointment.ics")
    assert calendar.get_content_type() == "text/calendar" and calendar.get_param("method") == "PUBLISH"
    text = calendar.get_content()
    assert f"UID:appointment-{made['id']}@" in text and "SUMMARY:Coffee\\, and talk" in text and "STATUS:CONFIRMED" in text
    assert "Google Calendar: https://calendar.google.com" in email.get_body(("plain",)).get_content()
  # The link page offers them with no login; the file opens only through a real invitation.
  token = token_of(ruth)
  client.cookies.clear()
  page = client.get(f"/appointment-answer?token={token}").text
  assert "Add it to your calendar" in page and f"appointment-calendar?token={token}" in page
  by_link = client.get(f"/appointment-calendar?token={token}")
  assert by_link.status_code == 200 and by_link.headers["content-type"].startswith("text/calendar") and "BEGIN:VEVENT" in by_link.text
  assert client.get("/appointment-calendar?token=nothing").status_code == 404
  address = f"/appointments/{made['id']}/calendar.ics"
  log_in("stranger")
  assert client.get(address).status_code == 404
  log_in("ruth")
  assert "BEGIN:VCALENDAR" in client.get(address).text
  # A cancellation sends the same event marked cancelled, with a later sequence.
  first_sequence = int(by_link.text.split("SEQUENCE:")[1].split("\r\n")[0])
  log_in("paul")
  client.delete(f"/appointments/{made['id']}")
  cancelled = next(part for part in addressed_to(mailbox, "ruth")[-1].iter_attachments() if part.get_filename() == "appointment.ics").get_content()
  assert "STATUS:CANCELLED" in cancelled and int(cancelled.split("SEQUENCE:")[1].split()[0]) >= first_sequence


def test_the_organizer_changes_the_time_and_everyone_is_asked_again_with_the_files(mailbox):
  ruth = sign_up("ruth")
  sam = sign_up("sam")
  sign_up("paul")
  log_in("paul")
  made = new_appointment(people=[{"id": ruth}, {"id": sam, "required": False}], note={"html": "<p>Bring cups</p>"},
                         files=[upload(PDF, "Agenda.pdf")]).json()["organized"][0]
  client.cookies.clear()
  client.post(f"/appointment-answer?token={token_of(ruth)}&answer=confirm")
  log_in("ruth")
  invitation = client.get("/appointments").json()["invited"][0]["my_invitation"]["id"]
  client.post(f"/appointment-invitations/{invitation}/proposals", json=soon(6))
  # Only the organizer may change it, and not to the time it has.
  assert client.put(f"/appointments/{made['id']}/time", json=soon(5)).status_code == 404
  log_in("paul")
  assert client.put(f"/appointments/{made['id']}/time", json=soon()).status_code == 422
  before = len(mailbox)
  changed = client.put(f"/appointments/{made['id']}/time", json={**soon(5), "time": "15:00"})
  assert changed.status_code == 200, changed.text
  appointment = changed.json()["organized"][0]
  assert "3:00 PM" in appointment["when"] and appointment["note_html"] == "<p>Bring cups</p>" and appointment["files"][0]["name"] == "Agenda.pdf"
  assert {each["status"] for each in appointment["invitations"]} == {"waiting"} and appointment["proposals"] == []
  # Everyone gets a "New time" invitation with the file and the calendar file; the organizer gets their copy.
  new_time = [email for email in mailbox[before:] if email["Subject"] == "New time: Coffee"]
  assert sorted(email["To"] for email in new_time) == sorted([f"ruth@{DOMAIN}", f"sam@{DOMAIN}", f"paul@{DOMAIN}"])
  for email in new_time:
    assert sorted(part.get_filename() for part in email.iter_attachments()) == ["Agenda.pdf", "appointment.ics"]
    assert "Bring cups" in body(email)
  # A required person busy at the new time blocks it (this appointment itself does not count).
  log_in("ruth")
  new_appointment(people=[{"id": sam}], title="Ruth's own", **{**soon(9), "time": "09:00"})
  log_in("paul")
  refused = client.put(f"/appointments/{made['id']}/time", json={**soon(9), "time": "09:30"})
  assert refused.status_code == 409 and "Ruth Test" in refused.json()["detail"]
  moved = client.put(f"/appointments/{made['id']}/time", json={**soon(5), "time": "15:30", "note": {"html": "<p>Bring <em>mugs</em><script>x()</script></p>"}})
  assert moved.status_code == 200 and moved.json()["organized"][0]["note_html"] == "<p>Bring <em>mugs</em></p>"
  assert "Bring mugs" in body([email for email in mailbox if email["To"] == f"ruth@{DOMAIN}"][-1])
  # An empty note clears it.
  cleared = client.put(f"/appointments/{made['id']}/time", json={**soon(5), "time": "16:00", "note": {"html": "<p><br></p>"}})
  assert cleared.json()["organized"][0]["note_html"] == ""


def test_an_administrator_records_answers_and_adds_and_removes_people(mailbox):
  ruth = sign_up("ruth")
  sam = sign_up("sam")
  naomi = sign_up("naomi")
  sign_up("paul")
  log_in("paul")
  appointment = new_appointment(people=[{"id": ruth}, {"id": sam}]).json()["organized"][0]
  invitations = {each["user_id"]: each["id"] for each in appointment["invitations"]}
  mailbox.clear()
  seen = appointments.admin_get(appointment["id"])
  assert {each["id"] for each in seen["can_invite"]} >= {naomi} and not {ruth, sam} & {each["id"] for each in seen["can_invite"]}
  # Ruth replied "yes" to the email: recorded for her; Sam is taken off; Naomi is added (optional).
  result = appointments.admin_change(
    appointment["id"],
    {"answers": {str(invitations[ruth]): "confirmed"}, "remove": [invitations[sam]], "add": [{"user_id": naomi, "required": False}]},
    "Pat Admin",
  )
  assert result == {"answered": [invitations[ruth]], "added": 1, "removed": [sam]}
  told = appointments.admin_tell(appointment["id"], result, "Pat Admin", True)
  assert told == {"invited": 1, "organizer": 2, "removed": 1}
  seen = {each["name"]: each for each in appointments.admin_get(appointment["id"])["invitations"]}
  assert set(seen) == {"Ruth Test", "Naomi Test"}
  assert seen["Ruth Test"]["status"] == "confirmed" and seen["Ruth Test"]["answered_by"] == "Pat Admin"
  assert seen["Naomi Test"]["required"] is False
  assert "Recorded for them by Pat Admin" in body([each for each in addressed_to(mailbox, "paul") if "confirmed" in each["Subject"]][0])
  assert "You are optional." in body(addressed_to(mailbox, "naomi")[0])
  assert "no longer invited" in body(addressed_to(mailbox, "sam")[0])
  # Her own answer later replaces it (and who recorded it).
  log_in("ruth")
  assert client.put(f"/appointment-invitations/{invitations[ruth]}", json={"confirm": False}).status_code == 200
  assert {each["name"]: each for each in appointments.admin_get(appointment["id"])["invitations"]}["Ruth Test"]["answered_by"] is None
  # Back to waiting; a wrong answer or someone not invited is refused; a cancelled appointment cannot be changed.
  appointments.admin_change(appointment["id"], {"answers": {str(invitations[ruth]): "waiting"}}, "Pat Admin")
  with pytest.raises(appointments.AppointmentProblem):
    appointments.admin_change(appointment["id"], {"answers": {str(invitations[ruth]): "maybe"}}, "Pat Admin")
  with pytest.raises(appointments.AppointmentProblem):
    appointments.admin_change(appointment["id"], {"answers": {"999999999": "confirmed"}}, "Pat Admin")
  with connect() as connection:
    connection.execute("UPDATE appointments SET cancelled_at = now() WHERE id = %s", (appointment["id"],))
  with pytest.raises(appointments.AppointmentProblem, match="cancelled"):
    appointments.admin_change(appointment["id"], {"answers": {str(invitations[ruth]): "confirmed"}}, "Pat Admin")
  assert appointment["id"] in {each["id"] for each in appointments.admin_list()}
