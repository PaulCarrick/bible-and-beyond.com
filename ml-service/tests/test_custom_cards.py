"""Tests for Make your own verse card (custom_cards.py) and the "Created by" line on the verse a day. Mail and
Telnyx are faked: nothing is sent. They use the real tables with their own users and pictures, temporary folders
(conftest.py), and remove their rows after."""

import base64
import random
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from PIL import Image

import accounts
import card_text
from card_text import VerseStyle
import custom_cards
import message_cards
import pii
import sms
import verse_a_day
import verse_images
from main import app
from search import connect
import pii_sql

PASSWORD = "correct horse battery"
DOMAIN = "custom-cards-test.example"
JOHN_3_16 = {"translation": "BSB", "book": 43, "chapter": 3, "verse": 16}
# The verse as an answer gives it (a range has its last verse; one verse None).
JOHN_3_16_FOUND = {**JOHN_3_16, "end_verse": None}
client = TestClient(app)


@pytest.fixture(autouse=True)
def outbox(monkeypatch):
  sent = {"emails": [], "texts": []}
  monkeypatch.setattr(accounts, "send_plain_message", lambda address, subject, text: None)
  monkeypatch.setattr(sms, "is_configured", lambda: True)
  monkeypatch.setattr(sms, "send_text", lambda number, text, media_url=None: sent["texts"].append((number, text, media_url)) or True)
  settings = lambda: {"from_address": "site@example.test"}
  record = lambda settings, email: sent["emails"].append(email)
  for module in (custom_cards, verse_a_day):
    monkeypatch.setattr(module, "load_mail_settings", settings)
    monkeypatch.setattr(module, "send_email", record)
  monkeypatch.setenv("SITE_URL", "https://site.example")
  custom_cards._sends.clear()

  def clear():
    with connect() as connection:
      pii_sql.delete_users(connection, f"%@{DOMAIN}")
      connection.execute("DELETE FROM verse_images WHERE id LIKE 'test-cc-%'")

  clear()
  client.cookies.clear()
  yield sent
  clear()


def add_picture(tmp_path, image_id="test-cc-sky", in_use=True):
  path = tmp_path / f"{image_id}.jpg"
  Image.new("RGB", (1600, 900), (120, 160, 220)).save(path, "JPEG")
  verse_images.upload(path, path.name, image_id, "Sky")
  if not in_use:
    verse_images.set_in_use(image_id, False)


def register(name, **extra):
  client.cookies.clear()
  response = client.post(
    "/account/register",
    json={"email": f"{name}@{DOMAIN}", "password": PASSWORD, "password_confirmation": PASSWORD, **extra},
  )
  assert response.status_code == 200, response.text
  user = response.json()["user"]
  with connect() as connection:
    connection.execute("UPDATE users SET email_verified_at = now() WHERE id = %s", (user["id"],))
  return user


def card(background="plain", **extra):
  return {**JOHN_3_16, "background": background, **extra}


def test_the_backgrounds_are_the_pictures_in_use_with_thumbnails_and_plain_last(tmp_path):
  add_picture(tmp_path)
  add_picture(tmp_path, "test-cc-hidden", in_use=False)
  found = client.get("/card-backgrounds").json()["backgrounds"]
  ids = [background["id"] for background in found]
  assert "test-cc-sky" in ids and "test-cc-hidden" not in ids
  assert ids[-1] == "plain" and found[-1]["thumbnail"] is None
  ours = next(background for background in found if background["id"] == "test-cc-sky")
  thumbnail = client.get(ours["thumbnail"])
  assert thumbnail.status_code == 200 and thumbnail.headers["content-type"] == "image/webp"
  # A picture out of use is never shown.
  assert client.get("/card-background/test-cc-hidden").status_code == 404


def test_the_preview_is_the_chosen_verse_on_the_chosen_background(tmp_path):
  add_picture(tmp_path)
  for background in ("plain", "test-cc-sky"):
    answer = client.get("/day-card/custom", params=card(background))
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["caption"] == "John 3:16 (BSB)" and body["verse"] == JOHN_3_16_FOUND
    assert body["image"].startswith("data:image/jpeg;base64,")
    assert base64.b64decode(body["image"].split(",", 1)[1])[:3] == b"\xff\xd8\xff"
  assert client.get("/day-card/custom", params=card("test-cc-nothing")).status_code == 422
  assert client.get("/day-card/custom", params={**card(), "translation": "NIV"}).status_code == 404


def test_only_a_logged_in_member_may_list_people_or_send_and_names_are_shown_never_addresses():
  assert client.get("/card-recipients").status_code == 401
  assert client.post("/day-card/send", json=card(email="someone@example.test")).status_code == 401
  ruth = register("ruth", first_name="Ruth", last_name="Lee")
  register("noname")
  ann = register("ann", first_name="Ann", last_name="Smith")
  people = client.get("/card-recipients").json()["recipients"]
  assert {"id": ruth["id"], "name": "Ruth Lee"} in people
  assert all(set(person) == {"id", "name"} for person in people)
  assert all("@" not in person["name"] for person in people)
  assert ruth["id"] in [person["id"] for person in people] and ann["id"] not in [person["id"] for person in people]


def test_a_card_to_a_site_user_goes_their_way_with_the_sender_and_created_by_line(outbox):
  ruth = register("ruth", first_name="Ruth", last_name="Lee")
  register("ann", first_name="Ann", last_name="Smith")
  answer = client.post("/day-card/send", json=card(recipient_id=ruth["id"]))
  assert answer.status_code == 200, answer.text
  assert {key: answer.json()[key] for key in ("sent_to", "ways")} == {"sent_to": "Ruth Lee", "ways": ["email"]}
  email = outbox["emails"][0]
  assert email["To"] == f"ruth@{DOMAIN}"
  assert email["Reply-To"] == f"ann@{DOMAIN}"
  assert email["Subject"] == "Ann Smith sent you a verse: John 3:16"
  plain = email.get_body(("plain",)).get_content()
  assert plain.startswith("For God so loved the world")
  assert "\nJohn 3:16 (BSB)\n" in plain and "Ann Smith made this card for you" in plain
  last_line = plain.rstrip().split("\n")[-1]
  assert last_line.startswith("Created by ") and last_line.endswith("(https://site.example)")
  html = email.get_body(("html",)).get_content()
  assert '<a href="https://site.example">https://site.example</a>' in html
  # The card is in the email, inline.
  assert any(part.get_content_type() == "image/jpeg" for part in email.walk())


def test_a_site_user_who_chose_texts_gets_the_card_as_a_picture_message(outbox):
  ruth = register("ruth", first_name="Ruth", last_name="Lee", phone="(555) 201-4567", phone_is_cell=True, send_via_sms=True)
  with connect() as connection:
    connection.execute("UPDATE users SET send_via_email = false WHERE id = %s", (ruth["id"],))
  register("ann", first_name="Ann", last_name="Smith")
  answer = client.post("/day-card/send", json=card(recipient_id=ruth["id"]))
  assert answer.status_code == 200, answer.text
  assert answer.json()["ways"] == ["text"]
  (number, text, media_url) = outbox["texts"][-1]
  assert "Ann Smith sent you a verse" in text and media_url.startswith("https://site.example/api/message-card/")


def test_a_card_to_a_typed_address_and_the_checks(outbox):
  ruth = register("ruth", first_name="Ruth", last_name="Lee")
  register("ann", first_name="Ann", last_name="Smith")
  answer = client.post("/day-card/send", json=card(email="friend@example.test"))
  assert answer.status_code == 200, answer.text
  assert {key: answer.json()[key] for key in ("sent_to", "ways")} == {"sent_to": "friend@example.test", "ways": ["email"]}
  assert outbox["emails"][-1]["To"] == "friend@example.test"
  assert client.post("/day-card/send", json=card(email="not an address")).status_code == 422
  assert client.post("/day-card/send", json=card()).status_code == 422
  assert client.post("/day-card/send", json=card(email="friend@example.test", recipient_id=ruth["id"])).status_code == 422
  assert client.post("/day-card/send", json=card(recipient_id=999999999)).status_code == 422


def test_a_member_may_send_only_so_many_cards_a_day(outbox, monkeypatch):
  monkeypatch.setattr(custom_cards, "SENDS_PER_DAY", 2)
  register("ann", first_name="Ann", last_name="Smith")
  # A card that could not go is not counted.
  monkeypatch.setattr(custom_cards, "load_mail_settings", lambda: (_ for _ in ()).throw(custom_cards.MailUnavailable("off")))
  assert client.post("/day-card/send", json=card(email="friend@example.test")).status_code == 503
  monkeypatch.setattr(custom_cards, "load_mail_settings", lambda: {"from_address": "site@example.test"})
  for _ in range(2):
    assert client.post("/day-card/send", json=card(email="friend@example.test")).status_code == 200
  refused = client.post("/day-card/send", json=card(email="friend@example.test"))
  assert refused.status_code == 429 and "tomorrow" in refused.json()["detail"]


def test_the_verse_a_day_email_ends_with_the_created_by_line(outbox):
  user = register("ann", first_name="Ann", last_name="Smith")
  moment = lambda day, hour, minute=0: datetime(2026, 3, day, hour, minute, tzinfo=timezone.utc)
  verse_a_day.save_subscription(user["id"], "07:00", "UTC", now=moment(1, 12))
  assert verse_a_day.send_due(moment(2, 7, 1), pause=0, chooser=random.Random(5))["sent"] == 1
  plain = outbox["emails"][0].get_body(("plain",)).get_content()
  lines = plain.rstrip().split("\n")
  assert lines[-2].startswith("Created by ") and lines[-2].endswith("(https://site.example)")
  assert lines[-1].startswith("To stop these emails")


# --- "Add my own message" (added 2026-11-28) ---------------------------------------------------------------

MESSAGE = (
  '<p onclick="steal()">Happy <strong>birthday</strong>, Ruth!</p>'
  '<p>Love, <em>Ann</em> <a href="javascript:alert(1)">click</a></p>'
  "<script>alert('no')</script><img src=x onerror=alert(1)>"
)
MESSAGE_TEXT = "Happy birthday, Ruth!\nLove, Ann click"


def test_the_card_keeps_the_line_breaks_of_a_message_and_runs_a_verse_on():
  size, lines = message_cards.fit_text("Happy birthday!\n\nLove, Ann", 2000, 900, keep_line_breaks=True)
  assert lines == ["Happy birthday!", "", "Love, Ann"]
  size, lines = message_cards.fit_text("Happy birthday!\n\nLove, Ann", 2000, 900)
  assert lines == ["Happy birthday! Love, Ann"]
  # A message too long for the card is still cut with "…".
  size, lines = message_cards.fit_text("word\n" * 400, 900, 900, keep_line_breaks=True)
  assert size == message_cards.SMALLEST_SIZE and lines[-1].endswith("…")


def test_the_preview_shows_the_message_cleaned_in_place_of_the_verse():
  answer = client.post("/day-card/custom", json=card(message=MESSAGE))
  assert answer.status_code == 200, answer.text
  body = answer.json()
  assert body["words"] == MESSAGE_TEXT
  # Nothing of the verse is shown on a card with a message (the verse is still sent back, as the card's place).
  assert body["caption"] == "" and body["verse"] == JOHN_3_16_FOUND
  assert body["image"].startswith("data:image/jpeg;base64,")
  # Without a message the card is the verse, as before (and the GET preview is unchanged).
  assert client.post("/day-card/custom", json=card()).json()["words"].startswith("For God so loved the world")
  assert client.get("/day-card/custom", params=card()).json()["words"].startswith("For God so loved the world")


def test_an_empty_or_too_long_message_is_refused():
  empty = client.post("/day-card/custom", json=card(message="<p><br></p>"))
  assert empty.status_code == 422 and "write something" in empty.json()["detail"]
  long = client.post("/day-card/custom", json=card(message="<p>" + "word " * 250 + "</p>"))
  assert long.status_code == 422 and f"{custom_cards.MESSAGE_TEXT_LIMIT:,}" in long.json()["detail"]


def test_a_card_with_a_message_is_emailed_with_its_formatting_and_nothing_unsafe(outbox):
  ruth = register("ruth", first_name="Ruth", last_name="Lee")
  register("ann", first_name="Ann", last_name="Smith")
  answer = client.post("/day-card/send", json=card(recipient_id=ruth["id"], message=MESSAGE))
  assert answer.status_code == 200, answer.text
  email = outbox["emails"][0]
  assert email["Subject"] == "Ann Smith sent you a card"
  plain = email.get_body(("plain",)).get_content()
  assert plain.startswith(MESSAGE_TEXT + "\n\nAnn Smith made this card for you")
  assert "For God so loved" not in plain and "John 3:16" not in plain and "Read it in context" not in plain
  html = email.get_body(("html",)).get_content()
  assert "<strong>birthday</strong>" in html and "<em>Ann</em>" in html
  for unsafe in ("<script", "onclick", "onerror", "javascript:", "<img src=x"):
    assert unsafe not in html
  # Nothing of the verse: no reference, and neither the picture nor the words link to it.
  assert "John 3:16" not in html and "read=BSB" not in html
  # It is kept on My cards with its message, ready to edit.
  kept = answer.json()["card"]
  assert kept["words"] == MESSAGE_TEXT and "<strong>birthday</strong>" in kept["message_html"]
  assert "onclick" not in kept["message_html"]


def test_a_card_with_a_message_by_text_says_card(outbox):
  ruth = register("ruth", first_name="Ruth", last_name="Lee", phone="(555) 201-4567", phone_is_cell=True, send_via_sms=True)
  with connect() as connection:
    connection.execute("UPDATE users SET send_via_email = false WHERE id = %s", (ruth["id"],))
  register("ann", first_name="Ann", last_name="Smith")
  answer = client.post("/day-card/send", json=card(recipient_id=ruth["id"], message="<p>Thinking of you</p>"))
  assert answer.status_code == 200, answer.text
  (number, text, media_url) = outbox["texts"][-1]
  assert "Ann Smith sent you a card: Thinking of you" in text and media_url
  assert "John 3:16" not in text and "read=BSB" not in text


def test_my_cards_keep_one_card_for_each_message(outbox):
  register("ann", first_name="Ann", last_name="Smith")
  save = lambda **extra: client.post("/saved-cards", json=card(**extra))
  plain_verse = save().json()["card"]
  assert plain_verse["message_html"] is None
  with_message = save(message="<p>Happy birthday</p>").json()["card"]
  assert with_message["id"] != plain_verse["id"] and with_message["words"] == "Happy birthday"
  assert with_message["caption"] == "" and plain_verse["caption"] == "John 3:16 (BSB)"
  # The same message again replaces that card; another message is another card.
  assert save(message="<p>Happy birthday</p>").json()["card"]["id"] == with_message["id"]
  other = save(message="<p>Get well soon</p>").json()["card"]
  cards = client.get("/saved-cards").json()["cards"]
  assert {saved["id"] for saved in cards} == {plain_verse["id"], with_message["id"], other["id"]}
  # Edit: the message changed on that card, the verse's own card untouched.
  edited = save(message="<p>Happy <em>belated</em> birthday</p>", card_id=with_message["id"]).json()["card"]
  assert edited["id"] == with_message["id"] and edited["message_html"] == "<p>Happy <em>belated</em> birthday</p>"
  # Sending the saved card sends its message.
  sent = client.post("/day-card/send", json={"saved_card_id": edited["id"], "email": "friend@example.test"})
  assert sent.status_code == 200, sent.text
  email = outbox["emails"][-1]
  assert email["Subject"] == "Ann Smith sent you a card"
  assert "<em>belated</em>" in email.get_body(("html",)).get_content()
  assert "John 3:16" not in email.get_body(("html",)).get_content()
  assert "John 3:16" not in email.get_body(("plain",)).get_content()


def test_a_card_can_be_a_range_of_verses_and_carry_a_youversion_bibles_copyright(monkeypatch):
  import verse_text
  import youversion_reader

  background = "plain"
  # A range in the site's own Bible.
  body = client.get("/day-card/custom", params={**JOHN_3_16, "end_verse": 17, "background": background}).json()
  assert body["caption"] == "John 3:16–17 (BSB)" and body["verse"]["end_verse"] == 17 and body["copyright"] == ""
  assert body["words"].startswith("For God so loved the world") and "to condemn the world" in body["words"]
  assert client.get("/day-card/custom", params={**JOHN_3_16, "end_verse": 40, "background": background}).status_code == 422
  # A YouVersion Bible (faked): its words, its short name and its copyright line, on the card and in the answer.
  chapter = {
    "translation": {"code": "YV-111", "abbreviation": "NIV11"}, "book_name": "John",
    "verses": [{"verse": 16, "label": "16", "text": "For God so loved the world..."}, {"verse": 17, "label": "17", "text": "For God did not send..."}],
    "copyright": "The Holy Bible, New International Version® NIV®\nCopyright © 1973, 1978, 1984, 2011 by Biblica, Inc.®\nUsed by permission.",
    "publisher_link": None,
  }
  monkeypatch.setattr(youversion_reader, "get_chapter", lambda code, book, number: chapter)
  drawn = {}
  real_render = custom_cards.message_cards.render

  def render(*arguments, **keywords):
    drawn.update(keywords)
    return real_render(*arguments, **keywords)

  monkeypatch.setattr(custom_cards.message_cards, "render", render)
  body = client.get("/day-card/custom", params={**JOHN_3_16, "translation": "YV-111", "end_verse": 17, "background": background}).json()
  assert body["caption"] == "John 3:16–17 (NIV)"
  assert body["copyright"] == "The Holy Bible, New International Version® NIV® Copyright © 1973, 1978, 1984, 2011 by Biblica, Inc.®"
  assert drawn["copyright"] == body["copyright"]
  assert verse_text.short_copyright("PUBLIC DOMAIN") == ""


def test_a_long_message_fits_and_is_drawn_as_the_editor_wrote_it():
  # Up to 1,000 characters of the member's own message fit on the card (drawn smaller), none cut off.
  words = " ".join(["Grace"] * 166)
  answer = client.post("/day-card/custom", json=card(message=f"<p>{words}</p>"))
  assert answer.status_code == 200 and answer.json()["words"] == words
  _, lines = card_text.fit(card_text.parse(f"<p>{words}</p>"), 900, 1000, 112, 26)
  assert not any(piece.text == "…" for line in lines for _, piece in line["pieces"])
  # The editor's formatting is kept (and only what is understood), the card is drawn with it, and the email has it.
  message = (
    '<p class="ql-align-center" onclick="x"><strong><em>Bold italic</em></strong> <span class="ql-font-serif">serif</span> '
    '<span class="ql-size-large" style="color: rgb(230, 0, 0); position: fixed;">red</span> x<sup>2</sup></p>'
    '<ol><li data-list="bullet"><span class="ql-ui"></span>one</li><li data-list="ordered" class="ql-indent-1">two</li></ol>'
    '<blockquote>quoted</blockquote><div class="ql-code-block-container"><div class="ql-code-block">code</div></div>'
    '<script>alert(1)</script><p class="ql-align-justify ql-evil"><a href="javascript:alert(1)">bad</a> <a href="https://example.org">good</a></p>'
  )
  cleaned = custom_cards.clean_message(message)
  html = cleaned["html"]
  assert '<p class="ql-align-center"><strong><em>Bold italic</em></strong> <span class="ql-font-serif">serif</span>' in html
  assert '<span class="ql-size-large" style="color:#e60000">red</span>' in html and "<sup>2</sup>" in html
  assert '<li data-list="bullet">one</li><li data-list="ordered" class="ql-indent-1">two</li>' in html
  assert "<blockquote>quoted</blockquote>" in html and '<div class="ql-code-block">code</div>' in html
  assert "script" not in html and "alert" not in html and "onclick" not in html and "fixed" not in html and "ql-evil" not in html
  assert '<a href="https://example.org"' in html and "bad" in html
  assert cleaned["text"].splitlines()[:3] == ["Bold italic serif red x2", "• one", "  1. two"]
  # Cleaning it again changes nothing (what is kept goes back into the editor as it was).
  assert custom_cards.clean_message(html)["html"] == html
  email = card_text.email_html(html)
  assert "text-align:center" in email and "color:#e60000" in email and "font-size:1.5em" in email and "•" in email
  answer = client.post("/day-card/custom", json=card(message=message))
  assert answer.status_code == 200 and answer.json()["image"].startswith("data:image/jpeg")
  assert client.post("/day-card/custom", json=card(message="<p><br></p>")).status_code == 422


def test_every_font_of_the_editor_is_kept_and_drawn_in_its_own_face():
  for name in card_text.FONTS:
    message = f'<p><span class="ql-font-{name}">Grace <strong>bold</strong> <em>italic</em></span></p>'
    html = custom_cards.clean_message(message)["html"]
    assert f'class="ql-font-{name}"' in html
    assert name in card_text.EMAIL_FONTS
    for bold in (False, True):
      for italic in (False, True):
        font, _, _ = card_text.font_for(name, bold, italic, 60)
        assert font.getlength("Grace") > 0
    assert client.post("/day-card/custom", json=card(message=message)).status_code == 200
  assert 'ql-font-comic' not in custom_cards.clean_message('<p><span class="ql-font-comic">x</span></p>')["html"]


def test_the_verse_is_written_in_the_style_chosen():
  plain = client.get("/day-card/custom", params=card()).json()["image"]
  # Nothing chosen: the card every verse had before.
  assert client.post("/day-card/custom", json=card()).json()["image"] == plain
  assert client.post("/day-card/custom", json=card(**VerseStyle().__dict__)).json()["image"] == plain
  images = {plain}
  for choice in ({"face": "cinzel"}, {"bold": False}, {"italic": True}, {"size": "small"}, {"color": "#ffd700"}):
    images.add(client.post("/day-card/custom", json=card(**choice)).json()["image"])
  assert len(images) == 6
  for bad in ({"face": "comic"}, {"size": "gigantic"}, {"color": "gold"}, {"color": "#12345"}):
    assert client.post("/day-card/custom", json=card(**bad)).status_code == 422
  # A message of one's own has the formatting of its editor, not the verse's.
  message = {"message": "<p>Grace</p>"}
  assert (
    client.post("/day-card/custom", json=card(**message)).json()["image"]
    == client.post("/day-card/custom", json=card(**message, face="cinzel", color="#ffd700")).json()["image"]
  )


def test_a_long_verse_in_a_huge_wide_font_still_fits_whole():
  words = " ".join(["Grace"] * 150)
  for face in ("script", *card_text.FONTS):
    blocks = card_text.verse_blocks(words, VerseStyle(face=face, size="huge"))
    _, lines = card_text.fit(blocks, 900, 988, card_text.VERSE_SIZES["huge"], 26)
    assert sum(piece.text == "Grace" for line in lines for _, piece in line["pieces"]) == 150
    assert sum(line["height"] for line in lines) <= 988 and all(line["width"] <= 901 for line in lines)


def test_the_words_can_stand_at_the_top_the_middle_or_the_bottom():
  from PIL import Image, ImageChops

  def words_of(position, **keywords):
    """The top and bottom of what is drawn on the card apart from the site's name (the last 120 pixels)."""
    empty = custom_cards.message_cards.plain_background()
    drawn = custom_cards.message_cards.render(empty, keywords.pop("text", "Jesus wept."), keywords.pop("caption", "John 11:35 (BSB)"), position=position, **keywords)
    without = Image.blend(empty, Image.new("RGB", empty.size, (0, 0, 0)), 0.28)
    area = (0, 0, empty.width, empty.height - 130)
    difference = ImageChops.difference(drawn, without).crop(area).convert("L").point(lambda value: 255 if value > 60 else 0)
    _, top, _, bottom = difference.getbbox()
    return top, bottom, empty.height

  for keywords in ({}, {"style": VerseStyle(face="lora", color="#ffd700")}, {"caption": "", "message_html": "<p>Grace<br>and peace</p>"}):
    top, middle, bottom = (words_of(position, **keywords) for position in ("top", "middle", "bottom"))
    assert top[0] < 160 and top[0] < middle[0] < bottom[0]
    # At the bottom it still ends above the site's name.
    assert bottom[2] - 300 < bottom[1] < bottom[2] - 135
  start = client.post("/day-card/custom", json=card()).json()["image"]
  assert client.post("/day-card/custom", json=card(position="middle")).json()["image"] == start
  assert client.post("/day-card/custom", json=card(position="top")).json()["image"] != start
  assert client.post("/day-card/custom", json=card(position="left")).status_code == 422


# --- "Retain verse" (added 2026-12-23) ------------------------------------------------------------------------


def rows_of_words(picture):
  """The first and last rows of the picture that hold white words, leaving out the site's name at the foot."""
  grey = picture.convert("L").crop((0, 0, picture.width, picture.height - message_cards.MARGIN - 45))
  box = grey.point(lambda value: 255 if value > 240 else 0).getbbox()
  return box[1], box[3]


def test_the_message_stands_at_the_very_top_or_bottom_and_position_moves_the_verse():
  small = VerseStyle(size="small")

  def drawn(place, position, message="<p>Happy birthday</p>"):
    return message_cards.render(
      message_cards.plain_background(), "Jesus wept.", "John 11:35 (BSB)", message_html=message, style=small,
      position=position, message_place=place,
    )

  for position in message_cards.POSITIONS:
    first, _ = rows_of_words(drawn("above", position))
    assert first < message_cards.MARGIN + 60, position
    _, last = rows_of_words(drawn("below", position))
    assert last > message_cards.HEIGHT - message_cards.MARGIN - 80 - 90, position
  # The message above: the verse goes down with its position.
  ends = [rows_of_words(drawn("above", position))[1] for position in message_cards.POSITIONS]
  assert ends[0] < ends[1] < ends[2]
  starts = [rows_of_words(drawn("below", position))[0] for position in message_cards.POSITIONS]
  assert starts[0] < starts[1] < starts[2]


def test_a_long_message_and_a_long_passage_fit_the_card_whole():
  words = " ".join(["blessing"] * 110)
  passage = " ".join(["everlasting"] * 150)
  blocks = card_text.parse(f"<p>{words}</p>")
  for width, height in message_cards.ORIENTATIONS.values():
    room = height - 2 * message_cards.MARGIN - 80
    message, gap, verse = message_cards._fit_message_and_verse(
      card_text.editor_html(blocks), passage, "Psalms 1:1–6 (BSB)", VerseStyle(), width - 2 * message_cards.MARGIN, room,
    )
    assert sum(line["height"] for line in [*message, gap, *verse]) <= room
    written = "".join(piece.text for line in message + verse for _, piece in line["pieces"])
    assert written.count("blessing") == 110 and written.count("everlasting") == 150 and "…" not in written


def test_a_retained_verse_is_previewed_kept_and_edited():
  assert client.post("/day-card/custom", json=card(message="<p>Hi</p>", message_place="beside")).status_code == 422
  above = client.post("/day-card/custom", json=card(message="<p>Happy birthday</p>", message_place="above")).json()
  assert above["caption"] == "John 3:16 (BSB)"
  assert above["words"].startswith("Happy birthday\nFor God so loved")
  below = client.post("/day-card/custom", json=card(message="<p>Happy birthday</p>", message_place="below")).json()
  assert below["words"].startswith("For God so loved") and below["words"].endswith("Happy birthday")
  # Without a message there is nothing to place.
  assert client.post("/day-card/custom", json=card(message_place="above")).json()["words"].startswith("For God so loved")
  register("ann", first_name="Ann")
  save = lambda **extra: client.post("/saved-cards", json=card(message="<p>Happy birthday</p>", **extra)).json()["card"]
  kept = save(message_place="below", face="lora")
  assert (kept["message_place"], kept["caption"], kept["words"], kept["face"]) == ("below", "John 3:16 (BSB)", "Happy birthday", "lora")
  alone = save(card_id=kept["id"])
  assert alone["id"] == kept["id"] and alone["message_place"] is None and alone["caption"] == ""


def test_a_retained_verse_is_in_the_email_and_the_text_with_its_link(outbox):
  ruth = register("ruth", first_name="Ruth", last_name="Jones")
  register("ann", first_name="Ann", last_name="Smith")
  answer = client.post("/day-card/send", json=card(recipient_id=ruth["id"], message=MESSAGE, message_place="below"))
  assert answer.status_code == 200, answer.text
  # The saved card, sent again, says the same: the verse's words are looked up again.
  assert client.post("/day-card/send", json={"saved_card_id": answer.json()["card"]["id"], "email": "friend@example.test"}).status_code == 200
  for email in outbox["emails"]:
    assert email["Subject"] == "Ann Smith sent you a card"
    plain = email.get_body(("plain",)).get_content()
    html = email.get_body(("html",)).get_content()
    first_line = MESSAGE_TEXT.split("\n")[0]
    for text in (plain, html):
      assert text.index("For God so loved") < text.index("John 3:16 (BSB)")
      assert "read=BSB&book=43&chapter=3&verse=16" in text.replace("&amp;", "&")
    assert plain.index("John 3:16 (BSB)") < plain.index(first_line)
    assert html.index("John 3:16 (BSB)</a>") < html.index("<strong>birthday</strong>")
    assert plain.count(first_line) == 1 and html.count("made this card for you") == 1
  number = "+13605550123"
  with connect() as connection:
    connection.execute(
      """UPDATE users SET sms_number = %s, sms_number_lookup = %s, sms_opt_in = true, phone_is_cell = true,
           send_via_sms = true, send_via_email = false WHERE id = %s""",
      (pii.encrypt(number), pii.phone_lookup(number), ruth["id"]),
    )
  sent = client.post("/day-card/send", json=card(recipient_id=ruth["id"], message="<p>Thinking of you</p>", message_place="below"))
  assert sent.status_code == 200, sent.text
  text = outbox["texts"][-1][1]
  assert "Ann Smith sent you a card: Thinking of you John 3:16 (BSB)" in text and "read=BSB" in text


def test_a_youversion_verse_beside_a_message_keeps_its_copyright_and_is_never_stored(outbox, monkeypatch):
  passage = {
    "text": "Licensed words", "caption": "John 3:16 (NIV)", "reference": "John 3:16", "copyright": "Copyright line",
    "copyright_notice": "Copyright line", "is_youversion": True,
    "verse": {"translation": "YV-111", "book": 43, "chapter": 3, "verse": 16, "end_verse": None},
  }
  monkeypatch.setattr(custom_cards.verse_text, "passage", lambda *arguments: dict(passage))
  register("ann", first_name="Ann")
  answer = client.post("/day-card/send", json={**card(email="friend@example.test", message="<p>Hi</p>", message_place="above"), "translation": "YV-111"})
  assert answer.status_code == 200, answer.text
  plain = outbox["emails"][0].get_body(("plain",)).get_content()
  assert plain.startswith("Hi\n\nLicensed words\nJohn 3:16 (NIV)\nCopyright line\n")
  with connect() as connection:
    row = connection.execute("SELECT saved_cards::text FROM saved_cards WHERE id = %s", (answer.json()["card"]["id"],)).fetchone()[0]
  assert "Licensed words" not in row and "Copyright line" in row
