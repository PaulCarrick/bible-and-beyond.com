"""Tests for Forms I am Working On (my_forms.py): the people a form is sent to see it, change it on the site or in its
PDF and mark it done; an outdated copy never overwrites newer answers; its sender sees only what they sent. They use the
real tables, only their own rows (form ids starting api-test-). Planning Center is never called."""

import io

import pytest
from pypdf import PdfReader

import api_forms
import form_receipts
import planning_center_form_forward
import public_forms
from search import connect
from tests.test_public_forms import (  # noqa: F401 (the fixtures are used by name)
  ADDRESS, DOWNLOAD, client, member_client, members, new_key, own_rows, public_form, submissions,
)

ANSWERS = b"full_name=Ruth&kind=Family&reply=email&fsb_download_id="


def account_id(member) -> int:
  return member.get("/account/me").json()["user"]["id"]


def key_in(content: bytes) -> bytes:
  return PdfReader(io.BytesIO(content)).get_fields()[public_forms.KEY_FIELD]["/V"].encode()


@pytest.fixture
def sent(tmp_path, members, monkeypatch):  # noqa: F811
  """(Ruth who sent a form, Sam in the office who gets it, the submission's id)."""
  ruth, sam = member_client("ruth"), member_client("sam")
  public_form(tmp_path, notify_user_ids=[account_id(sam)])
  assert client.post(ADDRESS, content=ANSWERS + key_in(ruth.get(DOWNLOAD).content)).status_code == 201

  def never(*_arguments, **_keywords):
    raise AssertionError("A form changed by the office is never sent to Planning Center.")

  monkeypatch.setattr(planning_center_form_forward, "start", never)
  monkeypatch.setattr(planning_center_form_forward, "will_forward", never)
  [kept] = submissions()
  return ruth, sam, kept["id"]


def test_only_the_people_a_form_is_sent_to_see_and_change_it(sent):
  ruth, sam, number = sent
  address = f"/my-forms/working-on/{number}"
  assert client.get(address).status_code == 401
  assert client.put(address + "/done", json={"done": True}).status_code == 401
  for path in ("", "/form", "/pdf", "/pdf?edit=true"):
    assert ruth.get(address + path).status_code == 404
    assert sam.get(address + path).status_code == 200
  assert ruth.put(address, json={"data": {"full_name": "X"}, "version": "x"}).status_code == 404
  assert ruth.put(address + "/done", json={"done": True}).status_code == 404
  hers, his = ruth.get("/my-forms").json(), sam.get("/my-forms").json()
  assert not hers["receives_forms"] and hers["working_on"] == []
  assert his["receives_forms"] and [form["id"] for form in his["working_on"]] == [number]
  # Taken off the form's list, it is gone.
  api_forms.update_template("api-test-public", {"title": "Prayer", "is_public": True, "notify_user_ids": []})
  assert sam.get(address).status_code == 404 and sam.get("/my-forms").json()["working_on"] == []


def test_a_change_on_the_site_is_saved_there_only_and_the_sender_sees_what_they_sent(sent):
  ruth, sam, number = sent
  address = f"/my-forms/working-on/{number}"
  # The PDF to edit has no hidden id.
  assert public_forms.KEY_FIELD not in PdfReader(io.BytesIO(sam.get(address + "/pdf?edit=true").content)).get_fields()
  version = sam.get(address + "/form").json()["version"]
  saved = sam.put(address, json={"data": {"full_name": "Ruth Lee", "not.a.field": "x"}, "version": version})
  assert saved.status_code == 200, saved.text
  kept = api_forms.get_submission(number)
  assert kept["data"] == {"full_name": "Ruth Lee", "kind": "Family", "reply": "email", "share": False}
  assert kept["user_id"] == account_id(ruth) and kept["office_updated_at"]
  # The version before is refused, and nothing is overwritten.
  assert sam.put(address, json={"data": {"full_name": "Old"}, "version": version}).status_code != 200
  assert api_forms.get_submission(number)["data"]["full_name"] == "Ruth Lee"

  shown = ruth.get(f"/my-forms/submissions/{number}")
  assert shown.status_code == 200 and "Ruth Lee" not in shown.text and "Ruth" in shown.text
  copy = ruth.get(f"/my-forms/submissions/{number}/pdf").content
  assert PdfReader(io.BytesIO(copy)).get_fields()["full_name"]["/V"] == "Ruth"
  # Sending that copy in again does not touch the office's work.
  refused = client.post(ADDRESS, content=b"full_name=Changed&kind=Family&reply=email&fsb_download_id=" + key_in(copy))
  assert refused.status_code == 409 and "already working on this form" in refused.text
  assert api_forms.get_submission(number)["data"]["full_name"] == "Ruth Lee"


def test_the_offices_pdf_is_worked_on_until_done_and_an_older_copy_is_refused(sent, monkeypatch):
  ruth, sam, number = sent
  first, second = (key_in(api_forms.filled_pdf(number)[0]) for _ in range(2))
  # A refused copy of the office's is no news for the person who sent the form.
  told = []
  monkeypatch.setattr(form_receipts, "tell_later", lambda user_id, *_rest: told.append(user_id))
  for name in (b"Ruth A", b"Ruth B"):
    answer = client.post(ADDRESS, content=b"full_name=" + name + b"&kind=Family&reply=email&fsb_download_id=" + first)
    assert answer.status_code == 201, answer.text
  outdated = client.post(ADDRESS, content=b"full_name=Older&kind=Family&reply=email&fsb_download_id=" + second)
  assert outdated.status_code == 409 and "open the newest copy" in outdated.text
  assert api_forms.get_submission(number)["data"]["full_name"] == "Ruth B"
  assert not [user_id for user_id in told if user_id]
  # The first answers are kept for the sender, not the ones between.
  assert "Ruth A" not in ruth.get(f"/my-forms/submissions/{number}").text


def test_done_moves_a_form_to_the_finished_ones_and_a_change_brings_it_back(sent):
  _ruth, sam, number = sent
  address = f"/my-forms/working-on/{number}"

  def shown():
    return sam.get("/my-forms").json()["working_on"][0]

  assert shown()["done_at"] is None
  assert sam.put(address + "/done", json={"done": True}).status_code == 200
  assert shown()["done_at"] and sam.get(address).status_code == 200
  assert sam.put(address + "/done", json={"done": False}).status_code == 200
  assert shown()["done_at"] is None and shown()["done_by"] == ""
  sam.put(address + "/done", json={"done": True})
  version = sam.get(address + "/form").json()["version"]
  assert sam.put(address, json={"data": {"reply": "phone"}, "version": version}).status_code == 200
  assert shown()["done_at"] is None


def test_the_sender_may_change_it_until_the_office_does(sent):
  ruth, _sam, number = sent
  copy = key_in(ruth.get(f"/my-forms/submissions/{number}/pdf").content)
  changed = client.post(ADDRESS, content=b"full_name=Ruth Ann&kind=Family&reply=email&fsb_download_id=" + copy)
  assert changed.status_code == 201
  assert api_forms.get_submission(number)["office_updated_at"] is None
  assert "Ruth Ann" in ruth.get(f"/my-forms/submissions/{number}").text


def test_a_form_changed_before_what_was_sent_was_kept_is_not_shown_to_its_sender(sent):
  ruth, _sam, number = sent
  with connect() as connection:
    connection.execute("UPDATE api_form_submissions SET office_updated_at = now() WHERE id = %s", (number,))
  for path in ("", "/pdf"):
    answer = ruth.get(f"/my-forms/submissions/{number}{path}")
    assert answer.status_code == 422 and "ask the office" in answer.json()["detail"]
