"""Tests for a member's own picture as the background of a verse card (card_pictures.py, custom_cards.py). Mail and
Telnyx are faked: nothing is sent. They use the real tables with their own accounts and groups, temporary folders
(conftest.py), and remove their rows after."""

import base64
import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

import accounts
import card_pictures
import custom_cards
import groups
import saved_cards
import site_users
import sms
from main import app
from search import connect
import pii_sql

PASSWORD = "correct horse battery"
DOMAIN = "card-pictures-test.example"
OWNER = 990301
JOHN_3_16 = {"translation": "BSB", "book": 43, "chapter": 3, "verse": 16}
ORIENTATION = 0x0112
MAKE = 0x010F
GPS = 0x8825
RED = (200, 30, 30)
BLUE = (30, 30, 200)
client = TestClient(app)


@pytest.fixture(autouse=True)
def outbox(monkeypatch):
  sent = []
  monkeypatch.setattr(accounts, "send_plain_message", lambda address, subject, text: None)
  monkeypatch.setattr(sms, "is_configured", lambda: False)
  for module in (custom_cards, groups):
    monkeypatch.setattr(module, "load_mail_settings", lambda: {"from_address": "site@example.test"})
    monkeypatch.setattr(module, "send_email", lambda settings, email, recipients=None: sent.append(email))
  monkeypatch.setenv("SITE_URL", "https://site.example")
  custom_cards._sends.clear()

  def clear():
    with connect() as connection:
      connection.execute("DELETE FROM member_groups WHERE owner_uid = %s", (OWNER,))
      pii_sql.delete_users(connection, f"%@{DOMAIN}")

  clear()
  client.cookies.clear()
  yield sent
  clear()


def register(name):
  client.cookies.clear()
  response = client.post(
    "/account/register",
    json={"email": f"{name}@{DOMAIN}", "password": PASSWORD, "password_confirmation": PASSWORD, "first_name": name.title(), "last_name": "Member"},
  )
  assert response.status_code == 200, response.text
  user = response.json()["user"]
  with connect() as connection:
    connection.execute("UPDATE users SET email_verified_at = now() WHERE id = %s", (user["id"],))
  return user


def file_of(picture, kind="JPEG", **options) -> bytes:
  output = io.BytesIO()
  picture.save(output, kind, **options)
  return output.getvalue()


def photo(width=800, height=1000, colour=RED) -> bytes:
  return file_of(Image.new("RGB", (width, height), colour))


def upload(data=None):
  answer = client.post("/card-pictures", content=photo() if data is None else data)
  assert answer.status_code == 200, answer.text
  return answer.json()["picture"]


def drawn(answer):
  assert answer.status_code == 200, answer.text
  return Image.open(io.BytesIO(base64.b64decode(answer.json()["image"].split(",", 1)[1]))).convert("RGB")


def is_mostly(colour, expected) -> bool:
  """Whether a pixel of the card (its background is darkened) is of the expected colour rather than the other."""
  strongest = max(range(3), key=lambda channel: colour[channel])
  return strongest == max(range(3), key=lambda channel: expected[channel])


def test_a_picture_becomes_the_background_of_the_card():
  register("ruth")
  picture = upload()
  assert picture["id"].startswith("own-") and picture["title"] == "Your picture"
  thumbnail = client.get(picture["thumbnail"])
  assert thumbnail.status_code == 200 and thumbnail.headers["content-type"] == "image/webp"
  assert "private" in thumbnail.headers["cache-control"]
  assert client.get("/card-pictures").json()["pictures"] == [picture]
  # The verse, and the member's own message, on it.
  card = drawn(client.get("/day-card/custom", params={**JOHN_3_16, "background": picture["id"]}))
  assert card.size == (1080, 1350) and is_mostly(card.getpixel((10, 10)), RED)
  card = drawn(client.post("/day-card/custom", json={**JOHN_3_16, "background": picture["id"], "message": "<p>Hello</p>"}))
  assert is_mostly(card.getpixel((10, 10)), RED)
  # The site's own backgrounds stay as they were for everyone.
  assert picture["id"] not in [background["id"] for background in client.get("/card-backgrounds").json()["backgrounds"]]


def test_a_sideways_photo_is_turned_upright_and_loses_where_it_was_taken():
  user = register("ruth")
  # As a phone keeps a photo taken upright: lying on its side, with a note of how to turn it (6: a quarter turn
  # clockwise). Its left half is red, which is the top once turned.
  sideways = Image.new("RGB", (1200, 900), BLUE)
  sideways.paste(RED, (0, 0, 600, 900))
  information = Image.Exif()
  information[ORIENTATION] = 6
  information[MAKE] = "Phone maker"
  information.get_ifd(GPS).update({1: "N", 2: (48.0, 36.0, 0.0), 3: "W", 4: (122.0, 49.0, 0.0)})
  data = file_of(sideways, exif=information)
  assert Image.open(io.BytesIO(data)).getexif().get_ifd(GPS)
  picture = upload(data)
  kept = Image.open(card_pictures.picture_file(user["id"], picture["id"]))
  assert kept.size == (900, 1200) and not kept.getexif() and "exif" not in kept.info
  assert is_mostly(kept.getpixel((450, 100)), RED) and is_mostly(kept.getpixel((450, 1100)), BLUE)
  card = drawn(client.get("/day-card/custom", params={**JOHN_3_16, "background": picture["id"]}))
  assert is_mostly(card.getpixel((10, 10)), RED) and is_mostly(card.getpixel((10, 1340)), BLUE)


def test_large_see_through_and_other_kinds_of_pictures():
  user = register("ruth")
  size_of = lambda picture: Image.open(card_pictures.picture_file(user["id"], picture["id"])).size
  assert size_of(upload(photo(4000, 3000))) == (2000, 1500)
  see_through = upload(file_of(Image.new("RGBA", (300, 300), (0, 0, 0, 0)), "PNG"))
  assert Image.open(card_pictures.picture_file(user["id"], see_through["id"])).getpixel((5, 5)) == (255, 255, 255)
  assert size_of(upload(file_of(Image.new("RGB", (300, 200)), "WEBP"))) == (300, 200)


def test_what_is_not_a_picture_or_is_too_large_is_refused():
  register("ruth")
  refused = {
    b"": "choose a picture",
    b"<svg xmlns='http://www.w3.org/2000/svg'/>": "not a picture",
    file_of(Image.new("RGB", (20, 20)), "TIFF"): "not a picture",
    b"\xff\xd8\xff" + b"0" * card_pictures.MAX_UPLOAD_BYTES: "at most 1 MB",
    # Small to send and enormous to open.
    file_of(Image.new("1", (8000, 8000)), "PNG"): "too large",
  }
  for data, why in refused.items():
    answer = client.post("/card-pictures", content=data)
    assert answer.status_code == 422 and why in answer.json()["detail"], answer.text
  assert client.get("/card-pictures").json()["pictures"] == []


def test_a_picture_is_only_ever_its_members():
  assert client.get("/card-pictures").status_code == 401
  assert client.post("/card-pictures", content=photo()).status_code == 401
  register("ruth")
  picture = upload()
  card = {**JOHN_3_16, "background": picture["id"]}

  def nothing_is_found(status_code):
    assert client.get(picture["thumbnail"]).status_code == status_code
    assert client.delete(f"/card-pictures/{picture['id']}").status_code == status_code
    assert client.get("/day-card/custom", params=card).status_code == 422
    assert client.post("/day-card/custom", json=card).status_code == 422

  client.cookies.clear()
  nothing_is_found(401)
  register("ben")
  nothing_is_found(404)
  assert client.get("/card-pictures").json()["pictures"] == []
  assert client.post("/saved-cards", json=card).status_code == 422
  assert client.post("/day-card/send", json={**card, "email": "someone@example.test"}).status_code == 422


def test_an_id_never_leads_out_of_the_members_folder():
  user = register("ruth")
  upload()
  for picture_id in ("own-", "own-../../x", "own-" + "0" * 32, "own-" + "0" * 31 + "/", "plain"):
    assert card_pictures.picture_file(user["id"], picture_id) is None


def test_a_member_keeps_so_many_and_can_remove_one(monkeypatch):
  user = register("ruth")
  monkeypatch.setattr(card_pictures, "MAX_PICTURES", 2)
  first, second = upload(), upload()
  assert [picture["id"] for picture in client.get("/card-pictures").json()["pictures"]] == [second["id"], first["id"]]
  answer = client.post("/card-pictures", content=photo())
  assert answer.status_code == 422 and "Remove one first" in answer.json()["detail"]
  card = client.post("/saved-cards", json={**JOHN_3_16, "background": first["id"]}).json()["card"]
  assert client.delete(f"/card-pictures/{first['id']}").json()["pictures"] == [second]
  assert len(list((card_pictures.folder() / str(user["id"])).iterdir())) == 2
  # The card made with it is still there; only drawing it again needs another background.
  assert client.get(f"/saved-cards/{card['id']}/image").status_code == 200
  answer = client.get("/day-card/custom", params={**JOHN_3_16, "background": first["id"]})
  assert answer.status_code == 422 and "no longer available" in answer.json()["detail"]
  upload()


def test_a_card_on_ones_own_picture_is_sent_and_goes_with_a_group_message(outbox):
  leader = register("leader")
  picture = upload()
  answer = client.post("/day-card/send", json={**JOHN_3_16, "background": picture["id"], "email": "someone@example.test"})
  assert answer.status_code == 200, answer.text
  assert outbox and "image/jpeg" in [part.get_content_type() for part in outbox[0].walk()]
  outbox.clear()
  card = saved_cards.list_cards(leader["id"])[0]
  assert card["background"] == picture["id"]
  # Removed since: the saved card is a picture of its own, so the group still gets it.
  client.delete(f"/card-pictures/{picture['id']}")
  register("member")
  group = groups.save_group(None, {"name": "Care group"}, OWNER, "Leader Member", f"leader@{DOMAIN}")
  groups.add_member(group["id"], {"email": f"member@{DOMAIN}"})
  details = {
    "subject": "Hello", "text": "See the card.",
    "saved_card": card["id"], "admin": {"uid": OWNER, "email": f"leader@{DOMAIN}"},
  }
  groups.send(group["id"], "message", details, "Leader Member", pause=0)
  attached = [part.get_payload(decode=True) for part in outbox[0].walk() if part.get_filename() == "verse-card.jpg"]
  assert attached and is_mostly(Image.open(io.BytesIO(attached[0])).convert("RGB").getpixel((10, 10)), RED)


def test_deleting_an_account_deletes_its_pictures():
  user = register("ruth")
  upload()
  site_users.delete_user(user["id"])
  assert not (card_pictures.folder() / str(user["id"])).exists()


# --- portrait or landscape ------------------------------------------------------------------------------------


def size_of(address: str) -> tuple[int, int]:
  return Image.open(io.BytesIO(base64.b64decode(address.split(",", 1)[1]))).size


def test_a_card_is_portrait_unless_landscape_is_chosen():
  chosen = {**JOHN_3_16, "background": "plain"}
  assert size_of(client.get("/day-card/custom", params=chosen).json()["image"]) == (1080, 1350)
  assert size_of(client.get("/day-card/custom", params={**chosen, "orientation": "landscape"}).json()["image"]) == (1350, 1080)
  message = {**chosen, "message": "<p>Praying for you</p><p>every <strong>morning</strong></p>"}
  assert size_of(client.post("/day-card/custom", json=message).json()["image"]) == (1080, 1350)
  assert size_of(client.post("/day-card/custom", json={**message, "orientation": "landscape"}).json()["image"]) == (1350, 1080)


def test_another_shape_is_refused():
  answer = client.get("/day-card/custom", params={**JOHN_3_16, "background": "plain", "orientation": "square"})
  assert answer.status_code == 422
  assert answer.json()["detail"] == "Choose portrait or landscape."


def test_a_landscape_card_on_ones_own_picture_is_kept_and_can_be_changed():
  register("ruth")
  picture = upload()
  chosen = {**JOHN_3_16, "background": picture["id"]}
  card = client.post("/saved-cards", json={**chosen, "orientation": "landscape"}).json()["card"]
  assert card["orientation"] == "landscape"
  assert Image.open(io.BytesIO(client.get(card["image"]).content)).size == (1350, 1080)
  changed = client.post("/saved-cards", json={**chosen, "card_id": card["id"]}).json()["card"]
  assert (changed["id"], changed["orientation"]) == (card["id"], "portrait")
  assert Image.open(io.BytesIO(client.get(changed["image"]).content)).size == (1080, 1350)


def test_a_landscape_card_is_sent_in_its_shape(outbox):
  register("ruth")
  answer = client.post(
    "/day-card/send", json={**JOHN_3_16, "background": "plain", "orientation": "landscape", "email": "someone@example.test"},
  )
  assert answer.status_code == 200, answer.text
  assert answer.json()["card"]["orientation"] == "landscape"
  picture = next(part for part in outbox[0].walk() if part.get_content_type() == "image/jpeg")
  assert Image.open(io.BytesIO(picture.get_payload(decode=True))).size == (1350, 1080)


def test_the_card_takes_the_proportions_of_ones_own_picture():
  register("ruth")
  # The picture's size, the shape chosen, and the card's size.
  expected = [
    ((1000, 1500), "portrait", (1080, 1620)),
    ((900, 1200), "portrait", (1080, 1440)),
    ((1500, 1000), "landscape", (1620, 1080)),
    # A square is of either shape.
    ((800, 800), "portrait", (1080, 1080)),
    ((800, 800), "landscape", (1080, 1080)),
    # Very long or wide: cut to twice as long as wide.
    ((400, 2000), "portrait", (1080, 2160)),
    ((2000, 400), "landscape", (2160, 1080)),
    # Of the other shape: cut to the usual card.
    ((1500, 1000), "portrait", (1080, 1350)),
    ((1000, 1500), "landscape", (1350, 1080)),
  ]
  for size, orientation, card_size in expected:
    picture = upload(photo(*size))
    chosen = {**JOHN_3_16, "background": picture["id"], "orientation": orientation}
    assert drawn(client.get("/day-card/custom", params=chosen)).size == card_size, (size, orientation)
    client.delete(f"/card-pictures/{picture['id']}")


def test_nothing_of_a_picture_of_the_cards_shape_is_cut_off(outbox):
  register("ruth")
  # Blue at the very top and bottom, which a card of the usual size would cut off.
  picture = Image.new("RGB", (1000, 1500), RED)
  picture.paste(BLUE, (0, 0, 1000, 60))
  picture.paste(BLUE, (0, 1440, 1000, 1500))
  chosen = {**JOHN_3_16, "background": upload(file_of(picture))["id"]}

  def is_whole(card) -> bool:
    return card.size == (1080, 1620) and all(is_mostly(card.getpixel((10, y)), BLUE) for y in (10, 1610))

  assert is_whole(drawn(client.get("/day-card/custom", params=chosen)))
  assert is_whole(drawn(client.post("/day-card/custom", json={**chosen, "message": "<p>Merry Christmas</p>"})))
  kept = client.post("/saved-cards", json=chosen).json()["card"]
  assert is_whole(Image.open(io.BytesIO(client.get(kept["image"]).content)).convert("RGB"))
  assert Image.open(io.BytesIO(client.get(kept["thumbnail"]).content)).size == (240, 360)
  # Emailed as drawn, and again as it was kept.
  for card in (chosen, {"saved_card_id": kept["id"]}):
    outbox.clear()
    answer = client.post("/day-card/send", json={**card, "email": "someone@example.test"})
    assert answer.status_code == 200, answer.text
    sent = next(part for part in outbox[0].walk() if part.get_content_type() == "image/jpeg")
    assert is_whole(Image.open(io.BytesIO(sent.get_payload(decode=True))).convert("RGB"))
