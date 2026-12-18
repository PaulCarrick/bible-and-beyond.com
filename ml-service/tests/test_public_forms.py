"""Tests for forms sent in from the PDF's own Submit button (public_forms.py, POST /v1/public/forms/{id}/submissions).
They use the real tables, only their own rows (form ids starting api-test-)."""

import io

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader, PdfWriter

import api_forms
import public_forms
from main import app
from search import connect
from tests.test_external_api import form_pdf, plain_pdf

client = TestClient(app)
ADDRESS = "/v1/public/forms/api-test-public/submissions"


def clean_up():
  with connect() as connection:
    connection.execute("DELETE FROM api_form_templates WHERE id LIKE 'api-test-%%'")


@pytest.fixture(autouse=True)
def own_rows():
  clean_up()
  public_forms.forget_counts()
  yield
  clean_up()
  public_forms.forget_counts()


def public_form(tmp_path, **details) -> dict:
  return api_forms.upload_template(
    "api-test-public", form_pdf(tmp_path / "prayer.pdf"), "prayer.pdf",
    {"title": "Prayer request", "is_public": True, **details}, "ruth",
  )


DOWNLOAD = "/v1/public/forms/api-test-public/form.pdf"


def downloaded() -> bytes:
  answer = client.get(DOWNLOAD)
  assert answer.status_code == 200 and answer.headers["content-type"] == "application/pdf"
  return answer.content


def new_key() -> str:
  """The hidden id of a new copy downloaded from the site."""
  return PdfReader(io.BytesIO(downloaded())).get_fields()[public_forms.KEY_FIELD]["/V"]


def keyed(body: bytes) -> bytes:
  """HTML form data as sent from a downloaded copy."""
  return body + b"&" + public_forms.KEY_FIELD.encode() + b"=" + new_key().encode()


def filled_pdf_bytes(tmp_path, values: dict) -> bytes:
  writer = PdfWriter(clone_from=PdfReader(io.BytesIO(downloaded())))
  writer.update_page_form_field_values(writer.pages[0], values, auto_regenerate=False)
  output = io.BytesIO()
  writer.write(output)
  return output.getvalue()


def submissions() -> list[dict]:
  return [api_forms.get_submission(row["id"]) for row in api_forms.list_submissions("api-test-public")["submissions"]]


def test_only_a_form_marked_public_takes_them_and_the_address_is_given(tmp_path):
  template = api_forms.upload_template("api-test-public", form_pdf(tmp_path / "p.pdf"), "p.pdf", {"title": "Prayer"}, "ruth")
  assert template["is_public"] is False
  assert template["public_submit_url"].endswith("/v1/public/forms/api-test-public/submissions")
  answer = client.post(ADDRESS, content=b"full_name=Ruth", headers={"Content-Type": "application/x-www-form-urlencoded"})
  assert answer.status_code == 404
  assert client.post("/v1/public/forms/api-test-missing/submissions", content=b"a=b").status_code == 404

  assert api_forms.update_template("api-test-public", {"title": "Prayer", "is_public": True})["is_public"] is True
  assert client.get(ADDRESS).status_code == 200
  # A form without fields of its own cannot be sent from a Submit button.
  api_forms.upload_template("api-test-plain", plain_pdf(tmp_path / "plain.pdf"), "plain.pdf", {"title": "Plain", "is_public": True}, "ruth")
  assert client.post("/v1/public/forms/api-test-plain/submissions", content=b"a=b").status_code == 404
  # Not taking forms.
  api_forms.update_template("api-test-public", {"title": "Prayer", "is_accepting": False})
  assert client.post(ADDRESS, content=b"full_name=Ruth").status_code == 409


def test_an_html_submit_is_kept_with_only_the_forms_fields(tmp_path):
  public_form(tmp_path)
  key = new_key().encode()
  answer = client.post(
    ADDRESS, content=b"full_name=Ruth+of+Moab&share=Yes&kind=Family&reply=phone&Submit=&extra=1&fsb_download_id=" + key,
    headers={"Content-Type": "application/x-www-form-urlencoded"},
  )
  assert answer.status_code == 201
  assert "received" in answer.text and answer.headers["api-version"] == "1.0"
  [kept] = submissions()
  assert kept["data"] == {"full_name": "Ruth of Moab", "share": True, "kind": "Family", "reply": "phone"}
  assert kept["source"] == "public" and kept["submitted_by"] == public_forms.SUBMITTED_BY and kept["token_id"] is None
  # The same again within a day is answered and not kept twice.
  again = client.post(ADDRESS, content=b"full_name=Ruth+of+Moab&share=Yes&kind=Family&reply=phone&fsb_download_id=" + key)
  assert again.status_code == 200 and "already" in again.text
  assert len(submissions()) == 1
  # The same copy sent again with other answers replaces the one it sent (the owner's rule, 2026-12-17).
  other = client.post(ADDRESS, content=b"full_name=Ruth+of+Moab&share=Yes&kind=Healing&reply=phone&fsb_download_id=" + key)
  assert other.status_code == 201 and "updated" in other.text
  [kept] = submissions()
  assert kept["data"]["kind"] == "Healing" and kept["updated_at"] and kept["updated_by"] == public_forms.SUBMITTED_BY
  # Once its copy has expired it is not taken.
  with connect() as connection:
    connection.execute("UPDATE api_form_download_keys SET expires_at = now() - interval '1 minute' WHERE template_id = 'api-test-public'")
  late = client.post(ADDRESS, content=b"full_name=Someone+else&fsb_download_id=" + key)
  assert late.status_code == 403 and "sent in already" in late.text
  assert len(submissions()) == 1


def test_the_pdf_xfdf_and_fdf_a_reader_sends_are_read_and_answered_with_fdf(tmp_path):
  public_form(tmp_path)
  pdf = filled_pdf_bytes(tmp_path, {"full_name": "Naomi", "kind": "Healing"})
  answer = client.post(ADDRESS, content=pdf, headers={"Content-Type": "application/pdf"})
  assert answer.status_code == 200 and answer.headers["content-type"] == "application/vnd.fdf"
  assert answer.content.startswith(b"%FDF-1.2") and b"/Status (Thank you." in answer.content

  xfdf = (
    b'<?xml version="1.0" encoding="UTF-8"?><xfdf xmlns="http://ns.adobe.com/xfdf/" xml:space="preserve">'
    b'<fields><field name="full_name"><value>Boaz</value></field><field name="share"><value>Off</value></field>'
    b'<field name="reply"><value>email</value></field><field name="fsb_download_id"><value>'
    + new_key().encode() + b'</value></field></fields></xfdf>'
  )
  assert b"Thank you" in client.post(ADDRESS, content=xfdf, headers={"Content-Type": "application/vnd.adobe.xfdf"}).content

  fdf = (
    b"%FDF-1.2\n1 0 obj\n<< /FDF << /Fields [ << /T (full_name) /V (Obed \\(son\\)) >> << /T (share) /V /Yes >> "
    b"<< /T (fsb_download_id) /V (" + new_key().encode() + b") >> ] "
    b"/F (prayer.pdf) >> >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF\n"
  )
  assert b"Thank you" in client.post(ADDRESS, content=fdf, headers={"Content-Type": "application/vnd.fdf"}).content

  kept = {submission["data"]["full_name"]: submission["data"] for submission in submissions()}
  assert kept["Naomi"]["kind"] == "Healing" and kept["Naomi"]["share"] is False
  assert kept["Boaz"] == {"full_name": "Boaz", "share": False, "reply": "email"}
  assert kept["Obed (son)"] == {"full_name": "Obed (son)", "share": True}


def test_empty_spammy_and_wrong_forms_are_refused_and_shown_to_the_reader(tmp_path, caplog):
  public_form(tmp_path)
  assert client.post(ADDRESS, content=b"full_name=&share=Off").status_code == 422
  links = "+".join(f"https://spam{number}.example" for number in range(6)).encode()
  assert client.post(ADDRESS, content=b"full_name=" + links).status_code == 422
  caplog.clear()
  assert client.post(ADDRESS, content=b"full_name=Ruth&kind=Nothing+like+it").status_code == 422
  # The log says why it was refused, never the answers.
  assert "was refused (422): The answers did not pass the form's checks." in caplog.text
  assert "Ruth" not in caplog.text and "Nothing like it" not in caplog.text
  # A reader gets the reason in the FDF's Status, with 200 so it shows it.
  refused = client.post(ADDRESS, content=b"%FDF-1.2\nnot really", headers={"Content-Type": "application/vnd.fdf"})
  assert refused.status_code == 200 and b"/Status (" in refused.content and b"could not be read" in refused.content
  assert submissions() == []


def test_too_many_from_one_address_are_refused(tmp_path):
  public_form(tmp_path)
  for number in range(public_forms.PER_VISITOR_SHORT):
    assert client.post(ADDRESS, content=keyed(f"full_name=Person+{number}".encode())).status_code == 201
  assert client.post(ADDRESS, content=keyed(b"full_name=One+more")).status_code == 429
  # Another address may still send it (the last X-Forwarded-For entry is nginx's).
  other = client.post(ADDRESS, content=keyed(b"full_name=Elsewhere"), headers={"X-Forwarded-For": "203.0.113.9, 198.51.100.7"})
  assert other.status_code == 201
  # Ten minutes on, the first address may send again.
  public_forms.forget_counts()
  assert client.post(ADDRESS, content=keyed(b"full_name=Later")).status_code == 201


def test_the_answer_to_a_reader_is_plain_ascii_with_its_brackets_escaped():
  answer = public_forms.fdf_answer("Thank you. “Prayer (urgent)” was received\\.")
  assert b"(Thank you. \"Prayer \\(urgent\\)\" was received\\\\.)" in answer
  assert answer.decode("ascii")


def test_only_a_copy_downloaded_from_the_site_is_taken_once_before_it_expires(tmp_path):
  template = public_form(tmp_path)
  assert template["download_days"] == 7
  assert template["public_download_url"].endswith("/v1/public/forms/api-test-public/form.pdf")
  # The copy has a hidden, read-only field with its own id; each download a new one.
  fields = PdfReader(io.BytesIO(downloaded())).get_fields()
  assert set(fields) == {"full_name", "share", "kind", "reply", public_forms.KEY_FIELD}
  assert new_key() != new_key()
  # Posted without a copy, or with a made-up id: refused.
  refused = client.post(ADDRESS, content=b"full_name=Ruth")
  assert refused.status_code == 403 and "downloaded" in refused.text
  assert client.post(ADDRESS, content=b"full_name=Ruth&fsb_download_id=made-up").status_code == 403
  # An id of another form's copy is refused too.
  api_forms.upload_template("api-test-other", form_pdf(tmp_path / "o.pdf"), "o.pdf", {"title": "Other", "is_public": True}, "ruth")
  other = PdfReader(io.BytesIO(client.get("/v1/public/forms/api-test-other/form.pdf").content)).get_fields()
  assert client.post(ADDRESS, content=b"full_name=Ruth&fsb_download_id=" + other[public_forms.KEY_FIELD]["/V"].encode()).status_code == 403
  # A copy past its days is refused; the days are set on the form.
  key = new_key()
  with connect() as connection:
    connection.execute("UPDATE api_form_download_keys SET expires_at = now() - interval '1 minute' WHERE template_id = 'api-test-public'")
  assert client.post(ADDRESS, content=b"full_name=Ruth&fsb_download_id=" + key.encode()).status_code == 403
  assert api_forms.update_template("api-test-public", {"title": "Prayer", "download_days": 30})["download_days"] == 30
  assert api_forms.update_template("api-test-public", {"title": "Prayer"})["download_days"] == 30
  with pytest.raises(api_forms.FormProblem):
    api_forms.update_template("api-test-public", {"title": "Prayer", "download_days": 0})
  key = new_key()
  with connect() as connection:
    days = connection.execute(
      "SELECT round(extract(epoch FROM expires_at - created_at) / 86400) FROM api_form_download_keys ORDER BY id DESC LIMIT 1"
    ).fetchone()[0]
  assert days == 30
  assert client.post(ADDRESS, content=b"full_name=Ruth&fsb_download_id=" + key.encode()).status_code == 201
  # A form not public offers no copy.
  api_forms.update_template("api-test-public", {"title": "Prayer", "is_public": False})
  assert client.get(DOWNLOAD).status_code == 404


MEMBERS_DOMAIN = "form-groups-test.example"
GROUP_PREFIX = "Form test group "


def make_group(name: str) -> int:
  import groups

  return groups.save_group(None, {"name": GROUP_PREFIX + name}, 9999, "Form tests", "")["id"]


def member_client(name: str, group_ids: tuple = ()) -> TestClient:
  """A client logged in on the site as an account that is a member of these groups."""
  import groups
  import pii_sql
  from accounts import hash_password, log_in

  with connect() as connection:
    pii_sql.insert_user(
      connection, email=f"{name}@{MEMBERS_DOMAIN}", password_hash=hash_password("a-good-password"),
      email_verified_at=pii_sql.Raw("now()"),
    )
  user, token = log_in(f"{name}@{MEMBERS_DOMAIN}", "a-good-password")
  for group_id in group_ids:
    groups.add_accounts(group_id, [user["id"]])
  member = TestClient(app)
  member.cookies.set("session", token)
  return member


@pytest.fixture
def members():
  import pii_sql

  def clean():
    with connect() as connection:
      pii_sql.delete_users(connection, email_like=f"%@{MEMBERS_DOMAIN}")
      connection.execute("DELETE FROM member_groups WHERE name LIKE %s", (GROUP_PREFIX + "%",))

  clean()
  yield
  clean()


def test_a_form_kept_to_some_groups_goes_only_to_their_members(tmp_path, members):
  anyone = public_form(tmp_path)
  assert anyone["group_ids"] == []
  assert client.get(DOWNLOAD).status_code == 200

  greeters, ushers, choir = make_group("Greeters"), make_group("Ushers"), make_group("Choir")
  ruth, sam, ann = member_client("ruth", (greeters,)), member_client("sam", (choir,)), member_client("ann")
  choices = api_forms.group_choices()
  assert {"id": greeters, "name": GROUP_PREFIX + "Greeters", "kind": "group"} in choices

  kept = api_forms.update_template("api-test-public", {"title": "Prayer request", "group_ids": [ushers, greeters, greeters]})
  assert kept["group_ids"] == sorted([ushers, greeters])
  assert kept["groups"] == [GROUP_PREFIX + "Greeters", GROUP_PREFIX + "Ushers"]
  assert client.get(DOWNLOAD).status_code == 403
  assert ruth.get(DOWNLOAD).status_code == 200
  assert sam.get(DOWNLOAD).status_code == 403
  assert ann.get(DOWNLOAD).status_code == 403

  # Leaving them out of a change keeps them; a group not on the site is refused; an empty list is everyone again.
  assert api_forms.update_template("api-test-public", {"title": "Prayer request"})["group_ids"] == sorted([ushers, greeters])
  with pytest.raises(api_forms.FormProblem):
    api_forms.update_template("api-test-public", {"title": "Prayer request", "group_ids": [greeters, 999999999]})
  with pytest.raises(api_forms.FormProblem):
    api_forms.update_template("api-test-public", {"title": "Prayer request", "group_ids": ["Greeters"]})

  # A group deleted since lets no one in: the form never opens to everyone by accident.
  api_forms.update_template("api-test-public", {"title": "Prayer request", "group_ids": [greeters]})
  with connect() as connection:
    connection.execute("DELETE FROM member_groups WHERE id = %s", (greeters,))
  gone = api_forms.get_template("api-test-public")
  assert gone["group_ids"] == [greeters] and gone["groups"] == []
  assert ruth.get(DOWNLOAD).status_code == 403

  assert api_forms.update_template("api-test-public", {"title": "Prayer request", "group_ids": []})["group_ids"] == []
  assert sam.get(DOWNLOAD).status_code == 200


def test_my_forms_lists_the_forms_offered_and_the_members_own_submissions_read_only(tmp_path, members):
  greeters = make_group("Greeters")
  public_form(tmp_path, group_ids=[greeters])
  api_forms.upload_template("api-test-anyone", form_pdf(tmp_path / "anyone.pdf"), "anyone.pdf",
                            {"title": "A form for anyone", "is_public": True}, "ruth")
  api_forms.upload_template("api-test-private", form_pdf(tmp_path / "private.pdf"), "private.pdf",
                            {"title": "Only through the API"}, "ruth")
  ruth = member_client("ruth", (greeters,))
  sam = member_client("sam")

  assert client.get("/my-forms").status_code == 401
  offered = lambda member: [form["id"] for form in member.get("/my-forms").json()["forms"]]
  assert offered(ruth) == ["api-test-anyone", "api-test-public"]
  assert offered(sam) == ["api-test-anyone"]  # no Planning Center connection is needed
  assert ruth.get("/my-forms").json()["forms"][1]["download_url"].endswith(DOWNLOAD)

  # A copy Ruth downloads is hers, and so is the form sent in with it; one downloaded logged out is nobody's.
  copy = ruth.get(DOWNLOAD)
  assert copy.status_code == 200
  key = PdfReader(io.BytesIO(copy.content)).get_fields()[public_forms.KEY_FIELD]["/V"]
  body = b"full_name=Ruth&kind=Family&" + public_forms.KEY_FIELD.encode() + b"=" + key.encode()
  sent = client.post(ADDRESS, content=body, headers={"Content-Type": "application/x-www-form-urlencoded"})
  assert sent.status_code == 201
  api_forms.update_template("api-test-public", {"title": "Prayer request", "group_ids": []})
  client.post(ADDRESS, content=keyed(b"full_name=Someone"), headers={"Content-Type": "application/x-www-form-urlencoded"})
  assert len(submissions()) == 2

  mine = ruth.get("/my-forms").json()["submissions"]
  assert [(found["form_id"], found["form_title"]) for found in mine] == [("api-test-public", "Prayer request")]
  assert sam.get("/my-forms").json()["submissions"] == []

  shown = ruth.get(f"/my-forms/submissions/{mine[0]['id']}").json()
  for value in ({"name": "full_name", "value": "Ruth"}, {"name": "share", "value": "No"}, {"name": "kind", "value": "Family"}):
    assert value in shown["values"]
  pdf = ruth.get(f"/my-forms/submissions/{mine[0]['id']}/pdf")
  assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"
  assert PdfReader(io.BytesIO(pdf.content)).get_fields()["full_name"]["/V"] == "Ruth"

  # Another member's, or someone logged out, cannot see it; nothing changes it.
  assert sam.get(f"/my-forms/submissions/{mine[0]['id']}").status_code == 404
  assert sam.get(f"/my-forms/submissions/{mine[0]['id']}/pdf").status_code == 404
  assert client.get(f"/my-forms/submissions/{mine[0]['id']}").status_code == 401
  assert ruth.put(f"/my-forms/submissions/{mine[0]['id']}", json={}).status_code == 405
  assert ruth.delete(f"/my-forms/submissions/{mine[0]['id']}").status_code == 405


def test_the_name_in_the_address_can_be_changed_and_the_old_addresses_keep_working(tmp_path):
  template = public_form(tmp_path)
  assert template["link_name"] == "api-test-public" and template["old_link_names"] == []
  old_key = new_key()

  renamed = api_forms.update_template("api-test-public", {"title": "Prayer request", "link_name": "api-test-prayer"})
  assert renamed["id"] == "api-test-public" and renamed["link_name"] == "api-test-prayer"
  assert renamed["old_link_names"] == ["api-test-public"]
  assert renamed["public_download_url"].endswith("/v1/public/forms/api-test-prayer/form.pdf")
  assert renamed["public_submit_url"].endswith("/v1/public/forms/api-test-prayer/submissions")

  # The new address downloads under the new name; the old one still works.
  new_copy = client.get("/v1/public/forms/api-test-prayer/form.pdf")
  assert new_copy.status_code == 200 and 'filename="api-test-prayer.pdf"' in new_copy.headers["content-disposition"]
  assert client.get(DOWNLOAD).status_code == 200
  # A copy downloaded before the change is still taken at the old Submit address, and one from the new address too.
  answer = client.post(ADDRESS, content=b"full_name=Ruth&fsb_download_id=" + old_key.encode(),
                       headers={"Content-Type": "application/x-www-form-urlencoded"})
  assert answer.status_code == 201
  new_key_value = PdfReader(io.BytesIO(new_copy.content)).get_fields()[public_forms.KEY_FIELD]["/V"]
  answer = client.post("/v1/public/forms/api-test-prayer/submissions",
                       content=b"full_name=Naomi&fsb_download_id=" + new_key_value.encode(),
                       headers={"Content-Type": "application/x-www-form-urlencoded"})
  assert answer.status_code == 201
  assert len(submissions()) == 2

  # Changing it again keeps every earlier name; going back to an earlier name takes it off that list.
  again = api_forms.update_template("api-test-public", {"title": "Prayer request", "link_name": "api-test-requests"})
  assert again["old_link_names"] == ["api-test-prayer", "api-test-public"]
  assert client.get("/v1/public/forms/api-test-prayer/form.pdf").status_code == 200
  back = api_forms.update_template("api-test-public", {"title": "Prayer request", "link_name": "api-test-prayer"})
  assert back["link_name"] == "api-test-prayer" and back["old_link_names"] == ["api-test-public", "api-test-requests"]

  # Leaving it out keeps it; a bad name, or one another form answers to, is refused and nothing changes.
  assert api_forms.update_template("api-test-public", {"title": "Prayer"})["link_name"] == "api-test-prayer"
  with pytest.raises(api_forms.FormProblem):
    api_forms.update_template("api-test-public", {"title": "Prayer", "link_name": "Not Allowed!"})
  api_forms.upload_template("api-test-other", form_pdf(tmp_path / "other.pdf"), "other.pdf",
                            {"title": "Other", "is_public": True}, "ruth")
  for taken in ("api-test-public", "api-test-prayer", "api-test-requests"):
    with pytest.raises(api_forms.FormProblem):
      api_forms.update_template("api-test-other", {"title": "Other", "link_name": taken})
  with pytest.raises(api_forms.FormProblem):
    api_forms.upload_template("api-test-requests", form_pdf(tmp_path / "third.pdf"), "third.pdf", {"title": "Third"}, "ruth")
  assert api_forms.get_template("api-test-other")["link_name"] == "api-test-other"
  assert api_forms.get_template("api-test-public")["title"] == "Prayer"


def test_a_submissions_filled_in_pdf_sent_in_again_replaces_it(tmp_path):
  """Staff fill in the ministry part of a submission's filled-in PDF and press its Submit button (2026-12-17)."""
  public_form(tmp_path)
  key = new_key().encode()
  assert client.post(ADDRESS, content=b"full_name=Ruth&kind=Family&reply=email&fsb_download_id=" + key).status_code == 201
  [kept] = submissions()
  content, _name = api_forms.filled_pdf(kept["id"])
  fields = PdfReader(io.BytesIO(content)).get_fields()
  assert fields["full_name"]["/V"] == "Ruth"
  copy_key = fields[public_forms.KEY_FIELD]["/V"].encode()
  assert copy_key != key
  # Unchanged: answered as received already.
  same = client.post(ADDRESS, content=b"full_name=Ruth&kind=Family&reply=email&fsb_download_id=" + copy_key)
  assert same.status_code == 200 and "already" in same.text
  # Changed: it replaces the submission, and no new one is made.
  changed = client.post(ADDRESS, content=b"full_name=Ruth&share=Yes&kind=Family&reply=phone&fsb_download_id=" + copy_key)
  assert changed.status_code == 201 and "updated" in changed.text
  [updated] = submissions()
  assert updated["id"] == kept["id"]
  assert updated["data"] == {"full_name": "Ruth", "share": True, "kind": "Family", "reply": "phone"}
  assert updated["submitted_at"] == kept["submitted_at"] and updated["updated_at"]
  # A form not taking the PDF's Submit button gets no such id in its filled-in PDF.
  api_forms.update_template("api-test-public", {"title": "Prayer", "is_public": False})
  content, _name = api_forms.filled_pdf(kept["id"])
  assert public_forms.KEY_FIELD not in PdfReader(io.BytesIO(content)).get_fields()
