"""Pictures put in the admin editors with their Image button (editor_images.py): checked and saved again without what
the camera wrote, served to anyone, kept in notices, emails and signatures, and every other picture dropped."""

import io
import json
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

import contact
import editor_images
import groups
import member_messages
import music
import pii_sql
from contact import FormattedCleaner, clean_message_html, check_rich_text
from editor_images import ImageProblem
from main import app
from search import connect
from site_users import create_user

ADDRESS = "@editor-images-test.example"
SETTINGS = {"from_address": "site@example.org", "default_domain": "example.org"}


@pytest.fixture(autouse=True)
def live_address(monkeypatch):
  monkeypatch.setenv("SITE_URL", "https://freestudy.bible")
  monkeypatch.delenv("PUBLIC_API_URL", raising=False)


def picture_file(tmp_path, kind="JPEG", size=(1600, 800), colour="red", name="picture", **options):
  path = tmp_path / name
  Image.new("RGBA" if len(colour) == 9 else "RGB", size, colour).save(path, kind, **options)
  return path


def uploaded(tmp_path, **options):
  return editor_images.upload(picture_file(tmp_path, **options))


def cleaned(html):
  return clean_message_html(html, FormattedCleaner)


def test_a_photograph_is_made_smaller_turned_and_loses_what_the_camera_wrote(tmp_path):
  exif = Image.Exif()
  exif[0x0112] = 6  # Turned a quarter.
  exif[0x010F] = "A camera"
  image = uploaded(tmp_path, exif=exif, size=(3200, 1600))
  assert (image["width"], image["height"]) == (1200, 2400)
  assert image["url"] == f"https://freestudy.bible/api/editor-image/{image['name']}"
  path, media_type = editor_images.image_file(image["name"])
  assert media_type == "image/jpeg"
  assert b"A camera" not in path.read_bytes()
  # The same picture again is the same file.
  assert uploaded(tmp_path, exif=exif, size=(3200, 1600))["name"] == image["name"]


def test_what_each_kind_is_saved_as(tmp_path):
  assert uploaded(tmp_path, kind="PNG")["name"].endswith(".png")
  # Mail programs do not all show WebP.
  assert uploaded(tmp_path, kind="WEBP")["name"].endswith(".png")
  see_through = uploaded(tmp_path, kind="PNG", colour="#ff000080", size=(50, 50))
  assert Image.open(editor_images.image_file(see_through["name"])[0]).mode == "RGBA"
  frames = [Image.new("RGB", (20, 20), colour) for colour in ("red", "blue")]
  frames[0].save(tmp_path / "moving", "GIF", save_all=True, append_images=frames[1:])
  moving = editor_images.upload(tmp_path / "moving")
  assert Image.open(editor_images.image_file(moving["name"])[0]).n_frames == 2


def test_other_files_are_refused(tmp_path, monkeypatch):
  for contents in (b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>", b"%PDF-1.7", b"", b"\xff\xd8\xff damaged"):
    (tmp_path / "file").write_bytes(contents)
    with pytest.raises(ImageProblem):
      editor_images.upload(tmp_path / "file")
  monkeypatch.setattr(editor_images, "MAX_BYTES", 10)
  with pytest.raises(ImageProblem, match="too large"):
    uploaded(tmp_path)
  assert not editor_images.folder().exists()


def test_it_is_served_without_a_login_and_only_by_its_name(tmp_path, monkeypatch):
  import main

  image = uploaded(tmp_path)
  assert "/editor-image/x".startswith(main.OPEN_PREFIXES_WITHOUT_LOGIN)
  client = TestClient(app)
  answer = client.get(f"/editor-image/{image['name']}")
  assert (answer.status_code, answer.headers["content-type"], answer.headers["x-content-type-options"]) == (200, "image/jpeg", "nosniff")
  assert client.get("/editor-image/" + "0" * 32 + ".jpg").status_code == 404
  assert client.get("/editor-image/..%2F..%2F.env").status_code == 404


def test_the_tool(tmp_path, monkeypatch):
  tool = Path(__file__).resolve().parent.parent / "scripts" / "manage_editor_images.py"

  def run(path):
    return json.loads(subprocess.run([sys.executable, str(tool), "upload", str(path)], capture_output=True, text=True).stdout)

  answer = run(picture_file(tmp_path))
  assert answer["ok"] and editor_images.image_file(answer["image"]["name"])
  (tmp_path / "words").write_text("not a picture")
  assert "not a picture" in run(tmp_path / "words")["error"]


def test_the_admin_editor_keeps_an_uploaded_picture_and_drops_every_other(tmp_path):
  image = uploaded(tmp_path)
  kept = (
    f'<img src="{image["url"]}" alt="The &quot;new&quot; hall" width="300" style="max-width:100%;height:auto">'
  )
  # As Drupal's editor writes it, after it was dragged to 300 wide.
  html = (
    f'<p>See <img src="{image["url"]}" data-entity-uuid="x" data-entity-type="file" alt="The &quot;new&quot; hall"'
    f' width="300" height="150" onerror="alert(1)" style="position:fixed"> here</p>'
  )
  assert cleaned(html) == f"<p>See {kept} here</p>"
  assert cleaned(cleaned(html)) == cleaned(html)
  # Without a width it is shown at most 600 wide; a short address and our other domain are the same picture.
  for source in (f"/api/editor-image/{image['name']}", f"https://bible-and-beyond.com/api/editor-image/{image['name']}"):
    assert cleaned(f'<img src="{source}">') == f'<img src="{image["url"]}" alt="" width="600" style="max-width:100%;height:auto">'
  # The editor writes the picture's own width when it was not dragged to another.
  assert 'width="600"' in cleaned(f'<img src="{image["url"]}" width="1200" height="600">')
  for source in (
    "https://example.org/tracker.gif", f"https://example.org/api/editor-image/{image['name']}", f"//example.org/api/editor-image/{image['name']}",
    "data:image/png;base64,AAAA", "javascript:alert(1)", f"https://freestudy.bible/api/editor-image/{'0' * 32}.jpg",
    f"https://freestudy.bible/api/account/../editor-image/{image['name']}", "https://[broken", "",
  ):
    assert cleaned(f'<p>a<img src="{source}" alt="x">b</p>') == "<p>ab</p>"


def test_members_text_never_keeps_a_picture(tmp_path):
  image = uploaded(tmp_path)
  assert clean_message_html(f'<p>Hello <img src="{image["url"]}" alt="x"></p>') == "<p>Hello </p>"


def test_a_picture_survives_a_paragraph_getting_its_words_size(tmp_path):
  image = uploaded(tmp_path)
  html = cleaned(f'<p><span style="font-size:11px">Small</span><img src="{image["url"]}" alt="A &amp; B"></p>')
  assert html.startswith('<p style="font-size:11px">')
  assert f'src="{image["url"]}"' in html and 'alt="A &amp; B"' in html
  assert cleaned(html).count("<img") == 1


def test_a_message_may_be_only_a_picture(tmp_path):
  image = uploaded(tmp_path)
  message = check_rich_text(f'<p><img src="{image["url"]}" alt="Picnic poster"></p>', 1000, 1000, "message", FormattedCleaner)
  assert message["text"] == "[Picture: Picnic poster]"
  with pytest.raises(contact.ContactProblem):
    check_rich_text('<p><img src="https://example.org/x.png" alt="x"></p>', 1000, 1000, "message", FormattedCleaner)


def test_a_notice_keeps_its_picture_when_it_is_changed(tmp_path):
  def clear():
    with connect() as connection:
      pii_sql.delete_users(connection, f"%{ADDRESS}")

  image = uploaded(tmp_path)
  clear()
  try:
    ruth = create_user(f"ruth{ADDRESS}", "a long enough password", email_verified=True, open_ai_queries=False, first_name="Ruth")
    whose = ("user", ruth["id"])
    member_messages.send(ruth["id"], {"html": f'<p>Picnic <img src="{image["url"]}" alt="Poster"></p>'}, "Paul")
    [notice] = member_messages.list_notices(*whose, "America/Chicago")
    opened = member_messages.get_notice(notice["id"], *whose)["html"]
    assert image["url"] in opened
    member_messages.update_notice(
      notice["id"], *whose, {"html": opened.replace("Picnic", "Big picnic"), "level": "notification", "effective_on": "", "expires_on": "", "timezone": "America/Chicago"},
    )
    [shown] = member_messages.take_unread(ruth["id"])
    assert "Big picnic" in shown["html"] and image["url"] in shown["html"]
  finally:
    clear()


def test_emails_carry_the_public_address(tmp_path):
  image = uploaded(tmp_path)
  html, text = groups.message_html(f'<p>Come! <img src="{image["url"]}" alt="Poster"></p>')
  group = {"id": 1, "name": "Deacons", "owner_name": "Paul", "owner_email": "paul@example.org"}
  signature = {"html": cleaned(f'<p><img src="{image["url"]}" alt="Logo" width="100"></p>'), "text": "[Picture: Logo]"}
  email = groups.compose_email(SETTINGS, group, "token", "Picnic", text, None, None, html=html, signature=signature)
  body = email.get_body(("html",)).get_content()
  assert body.count(f'<img src="{image["url"]}"') == 2 and 'width="100"' in body
  assert "[Picture: Poster]" in email.get_body(("plain",)).get_content()
  assert "cms." not in email.as_string()


def test_a_songs_words_keep_an_uploaded_picture(tmp_path):
  image = uploaded(tmp_path)
  html, text = music.clean_lyrics_html(f'<p>Verse one</p><p><img src="{image["url"]}" alt="Score"></p>')
  assert image["url"] in html and "Verse one" in text
