"""Make your own verse card (added 2026-11-26 at the owner's request), on the Verse of the day page: a visitor chooses
a Bible stored on this site, a verse and a background (one of the verse a day pictures in use, shown as
thumbnails, or the plain deep blue), sees the card, and downloads it or sends it.

- The card is drawn exactly like the Verse of the day (message_cards.render), on the chosen background.
- Anyone may make and download a card. Sending needs a logged-in member (so the site's email cannot be used by
  strangers), at most SENDS_PER_DAY cards a day for each account (kept in memory, so a restart resets it).
- A card goes to a site user chosen by name (the way they chose on My account: email, text or both, the text as a
  picture message), or to an email address typed in. Its email names the sender, has Reply-To their address when
  they have one, and ends with the "Created by" line. Addresses are never shown to the sender or logged.
- A date and time to send it later (added 2026-12-22 at the owner's request) is scheduled_cards.py.
- The card is saved like a picture message's (message_cards.save_card: a random name, deleted after a week), as
  an email carries it inline and a text fetches it from its address.
- "Add my own message" (added 2026-11-28 at the owner's request): the member's own words, written in the rich text
  editor, take the place of the verse's words on the card (the reference stays under them). Since 2026-12-04 the
  card shows it as the editor does (card_text.py: fonts, sizes, bold, italics, colours, alignment, lists...); the
  HTML is read and rebuilt there, keeping only what it understands, and the email shows it with inline styles.
- "Retain verse" (added 2026-12-23 at the owner's request), beside it: the card keeps the verse and its reference, with
  the message above or below them (message_place), and so do the email and the text.
- Font, style, size and color of the verse and its reference (added 2026-12-22 at the owner's request;
  card_text.VerseStyle), starting as every card was before. An own message keeps the formatting of its editor instead.
- Position (the same day, the owner's request): the words at the top, the middle or the bottom of the card, a verse or an
  own message alike.
- "Use your own picture" (added 2026-12-22 at the owner's request): a logged-in member's uploaded picture as the
  background (card_pictures.py). Only that member can use it, so the functions here take who is asking. The card
  takes such a picture's proportions, so none of it is cut off (message_cards.card_size).
"""

import base64
import html
import io
import logging
import time
from email.message import EmailMessage

import card_pictures
import card_videos
import email_copies
import message_cards
import verse_text
import saved_cards
import sms
import verse_images
from accounts import site_link
import card_text
from card_text import VerseStyle
from contact import EMAIL_LIMIT, EMAIL_PATTERN, MailUnavailable, load_mail_settings, send_email
import pii
from search import connect
from site_settings import get_public_settings

logger = logging.getLogger("custom_cards")

PLAIN = "plain"
SENDS_PER_DAY = 20
# A member's own message: the most HTML taken from the editor, and the most words (as plain text) that still fit the
# card at a size that reads (past that the card would cut it with "…").
MESSAGE_HTML_LIMIT = 60000
MESSAGE_TEXT_LIMIT = 1000
_sends: dict[int, list[float]] = {}


class CardProblem(Exception):
  """The card cannot be made or sent; the text is fit for the visitor."""

  def __init__(self, message: str, status_code: int = 422):
    super().__init__(message)
    self.status_code = status_code


# --- the backgrounds ----------------------------------------------------------------------------------------


def backgrounds() -> list[dict]:
  """The backgrounds to choose from: the verse a day pictures in use (newest first), each with the address of its
  thumbnail, then the plain one."""
  found = [
    {
      "id": image["id"],
      "title": image["title"],
      # The upload time as a version, so a replaced picture is fetched again.
      "thumbnail": f"/card-background/{image['id']}?v=" + "".join(c for c in image["created_at"][:19] if c.isdigit()),
    }
    for image in verse_images.list_images()
    if image["in_use"] and image["file_present"]
    and (verse_images.images_folder() / verse_images.thumbnail_name(image["id"])).is_file()
  ]
  return found + [{"id": PLAIN, "title": "Plain blue", "thumbnail": None}]


def background_thumbnail(image_id: str):
  """The thumbnail file of a picture in use, or None (a picture not in use is never shown)."""
  image = verse_images.get_image(image_id)
  if image is None or not image["in_use"]:
    return None
  path = verse_images.images_folder() / verse_images.thumbnail_name(image_id)
  return path if path.is_file() else None


def _background(background_id: str, user_id: int | None):
  """The background to draw on; a member's own picture only for that member (user_id, None when logged out)."""
  if card_pictures.is_own(background_id):
    path = card_pictures.picture_file(user_id, background_id) if user_id is not None else None
    if path is None:
      raise CardProblem("That picture is no longer available. Choose another background.")
    return path
  if background_id == PLAIN:
    return message_cards.plain_background()
  image = verse_images.get_image(background_id)
  if image is None or not image["in_use"] or not image["file_present"]:
    raise CardProblem("That background is no longer available. Choose another.")
  return verse_images.images_folder() / image["file_name"]


# --- the card -----------------------------------------------------------------------------------------------


def clean_message(message_html: str | None) -> dict | None:
  """A member's own message for the card, cleaned ({"html", "text"}), or None when there is none."""
  if message_html is None:
    return None
  try:
    return card_text.clean(message_html, MESSAGE_HTML_LIMIT, MESSAGE_TEXT_LIMIT)
  except card_text.MessageProblem as problem:
    raise CardProblem(str(problem))


def _find(translation: str, book: int, chapter: int, verse: int, end_verse: int | None = None) -> dict:
  """The verse or verses (verse to end_verse, in one chapter), in a Bible of this site or a YouVersion Bible
  (verse_text.py; added 2026-12-04 at the owner's request), with the Bible's copyright line."""
  try:
    found = verse_text.passage(translation, book, chapter, verse, end_verse)
  except verse_text.PassageProblem as problem:
    raise CardProblem(str(problem), problem.status_code) from problem
  if found is None:
    raise CardProblem("That verse was not found in that Bible.", 404)
  return found


def _draw(translation: str, book: int, chapter: int, verse: int, background_id: str, message_html: str | None = None,
          end_verse: int | None = None, style: VerseStyle = VerseStyle(), align: str = "center",
          user_id: int | None = None, orientation: str = message_cards.DEFAULT_ORIENTATION,
          position: str = message_cards.DEFAULT_POSITION, message_place: str | None = None):
  """The verse (with "text" the words on the card: the member's own message when there is one, and "message_html"
  that message cleaned, else None) and the card drawn. message_place: with a message, the verse is kept too, the
  message "above" or "below" it; "verse_text" then has the verse's words."""
  found = _find(translation, book, chapter, verse, end_verse)
  message = clean_message(message_html)
  if message_place is not None and message_place not in message_cards.MESSAGE_PLACES:
    raise CardProblem("Choose Above Verse or Below Verse.")
  found = {**found, "message_html": None, "message_place": message_place if message else None}
  if message and message_place:
    found.update(text=message["text"], message_html=message["html"], verse_text=found["text"])
  elif message:
    # A card with the member's own message carries nothing of the verse (the owner's rule, 2026-11-28): no caption
    # on the card, in the email or the text. The verse is still kept (the saved card's place), never shown.
    found.update(text=message["text"], message_html=message["html"], caption="", copyright="")
    # The message has the formatting of its editor, not the verse's.
    style = VerseStyle()
  if style.problem():
    raise CardProblem(style.problem())
  found["style"] = style
  if align not in message_cards.ALIGNMENTS:
    raise CardProblem("Choose how to line up the words from the list.")
  found["align"] = align
  if orientation not in message_cards.ORIENTATIONS:
    raise CardProblem("Choose portrait or landscape.")
  found["orientation"] = orientation
  if position not in message_cards.POSITIONS:
    raise CardProblem("Choose top, middle or bottom.")
  found["position"] = position
  card = message_cards.render(
    _background(background_id, user_id), found.get("verse_text") or found["text"], found["caption"], keep_line_breaks=bool(message), copyright=found["copyright"],
    style=style, align=align, message_html=found["message_html"], orientation=orientation,
    shows_whole_picture=card_pictures.is_own(background_id), position=position, message_place=found["message_place"],
  )
  return found, card


def preview(translation: str, book: int, chapter: int, verse: int, background_id: str, message_html: str | None = None,
            end_verse: int | None = None, style: VerseStyle = VerseStyle(), align: str = "center",
            user_id: int | None = None, orientation: str = message_cards.DEFAULT_ORIENTATION,
            position: str = message_cards.DEFAULT_POSITION, message_place: str | None = None) -> dict:
  """The card as it will look, inline (a data: address), with its words (the verse's, or the member's own message)
  and caption. user_id: the member asking, None when logged out."""
  found, card = _draw(translation, book, chapter, verse, background_id, message_html, end_verse, style, align, user_id, orientation, position, message_place)
  buffer = io.BytesIO()
  card.save(buffer, "JPEG", quality=message_cards.JPEG_QUALITY, optimize=True, progressive=True)
  return {
    "words": "\n".join(words_in_order(found)),
    "caption": found["caption"],
    "copyright": found["copyright"],
    "image": "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode(),
    "verse": found["verse"],
  }


def words_in_order(found: dict) -> list[str]:
  """The words of a card from the top, without the reference: the message and the verse when it has both."""
  if not found.get("message_place"):
    return [found["text"]]
  both = [found["text"], found["verse_text"]]
  return both if found["message_place"] == "above" else both[::-1]


# --- who a card can go to -----------------------------------------------------------------------------------

_NAME = "NULLIF(concat_ws(' ', first_name, last_name), '')"


def recipients(viewer_id: int) -> list[dict]:
  """The site users a member may send a card to: the other open accounts that have a name, by name ({id, name};
  never an address)."""
  with connect() as connection:
    rows = connection.execute(
      f"""
      SELECT id, {_NAME} FROM users
      WHERE disabled_at IS NULL AND id <> %s AND {_NAME} IS NOT NULL
      ORDER BY lower({_NAME}), id
      """,
      (viewer_id,),
    ).fetchall()
  return [{"id": row[0], "name": row[1]} for row in rows]


def _sender_name(sender: dict) -> str:
  name = " ".join(part for part in (sender.get("first_name"), sender.get("last_name")) if part)
  return name or "A member"


def check_limit(sender_id: int, now: float | None = None) -> None:
  """Refuses a member who has sent SENDS_PER_DAY cards in the last day. Only cards that went are counted."""
  now = now or time.time()
  recent = [moment for moment in _sends.get(sender_id, []) if now - moment < 24 * 60 * 60]
  _sends[sender_id] = recent
  if len(recent) >= SENDS_PER_DAY:
    raise CardProblem(f"You have sent {SENDS_PER_DAY} cards today, the most for one day. Please try again tomorrow.", 429)


def count_send(sender_id: int) -> None:
  _sends.setdefault(sender_id, []).append(time.time())


# --- sending ------------------------------------------------------------------------------------------------


def verse_link(verse: dict) -> str:
  return site_link(f"read={verse['translation']}&book={verse['book']}&chapter={verse['chapter']}&verse={verse['verse']}")


def compose_email(settings: dict, address: str, found: dict, card, sender: dict) -> EmailMessage:
  """The card's email: the verse and its reference, which link to the verse, the card inline, and the Created by
  line. A card with the member's own message has nothing of the verse: the message (with its formatting in the
  HTML version), no reference and no link to the verse; one that keeps the verse has both, as they stand on the card.
  A video (card.link) is its picture with a play mark, linked
  to the video's page on the site, with a link under the words; nothing is attached."""
  name = _sender_name(sender)
  title = get_public_settings()["title"]
  watch = ["", f"Watch the video: {card.link}"] if card.link else []
  email = EmailMessage()
  if found.get("message_html"):
    email["Subject"] = f"{name} sent you a card"
  else:
    email["Subject"] = f"{name} sent you a verse: {found['reference']}"
  email["From"] = settings["from_address"]
  email["To"] = address
  if sender.get("email"):
    email["Reply-To"] = sender["email"]
  if found.get("message_place"):
    message_div = f'<div style="max-width:640px;font-size:18px;line-height:1.5;margin:0 0 16px;">{card_text.email_html(found["message_html"])}</div>'
    link = verse_link(found["verse"])
    verse_lines = [line for line in (found["verse_text"], found["caption"]) if line]
    notice = [found["copyright"]] if found.get("copyright") else []
    verse_div = '<div style="margin:0 0 16px;">' + message_cards.linked_lines_html(verse_lines, link) + "".join(
      f'<p style="margin:0;font-size:13px;color:#666;">{html.escape(line)}</p>' for line in notice
    ) + "</div>"
    parts = [(found["text"], message_div), ("\n".join(verse_lines + notice), verse_div)]
    if found["message_place"] == "below":
      parts.reverse()
    lead = "\n\n".join(text for text, _ in parts)
    email.set_content(
      "\n".join([
        lead, *watch, "", f"{name} made this card for you on {title}.", "", f"Read it in context: {link}", "", "--", message_cards.created_by(),
      ]) + "\n"
    )
    message_cards.attach_to_email(
      email, card, " ".join([*words_in_order(found), found["caption"]]), link=link, linked_lines=len(lead.split("\n")),
      lead_html="".join(part for _, part in parts),
    )
    return email
  if found.get("message_html"):
    email.set_content(
      "\n".join([found["text"], *watch, "", f"{name} made this card for you on {title}.", "", "--", message_cards.created_by()]) + "\n"
    )
    lead_html = f'<div style="max-width:640px;font-size:18px;line-height:1.5;">{card_text.email_html(found["message_html"])}</div>'
    message_cards.attach_to_email(
      email, card, found["text"], link=None, linked_lines=len(found["text"].split("\n")), lead_html=lead_html,
    )
    return email
  email.set_content(
    "\n".join(
      [
        found["text"],
        found["caption"],
        *([found["copyright"]] if found.get("copyright") else []),
        *watch,
        "",
        f"{name} made this card for you on {title}.",
        "",
        f"Read it in context: {verse_link(found['verse'])}",
        "",
        "--",
        message_cards.created_by(),
      ]
    )
    + "\n"
  )
  message_cards.attach_to_email(email, card, f"{found['text']} {found['caption']}", link=verse_link(found["verse"]), linked_lines=2)
  return email


def save(
  user_id: int,
  translation: str,
  book: int,
  chapter: int,
  verse: int,
  background_id: str,
  card_id: int | None = None,
  message_html: str | None = None,
  end_verse: int | None = None,
  style: VerseStyle = VerseStyle(),
  align: str = "center",
  orientation: str = message_cards.DEFAULT_ORIENTATION,
  position: str = message_cards.DEFAULT_POSITION,
  message_place: str | None = None,
  as_copy: bool = False,
) -> dict:
  """Draws the card (with the member's own message when given) and keeps it on the member's My cards
  (saved_cards.py); card_id: the saved card being edited; as_copy: "Save a Copy", a new card beside the others. The
  page calls it when a logged-in member downloads a card."""
  found, picture = _draw(translation, book, chapter, verse, background_id, message_html, end_verse, style, align, user_id, orientation, position, message_place)
  try:
    return saved_cards.keep(user_id, found, background_id, picture, card_id, as_copy)
  except saved_cards.SavedCardProblem as problem:
    raise CardProblem(str(problem), problem.status_code)


def send(
  sender: dict,
  translation: str | None,
  book: int | None,
  chapter: int | None,
  verse: int | None,
  background_id: str | None,
  recipient_id: int | None = None,
  email_address: str | None = None,
  saved_card_id: int | None = None,
  editing_card_id: int | None = None,
  message_html: str | None = None,
  end_verse: int | None = None,
  style: VerseStyle = VerseStyle(),
  align: str = "center",
  orientation: str = message_cards.DEFAULT_ORIENTATION,
  position: str = message_cards.DEFAULT_POSITION,
  message_place: str | None = None,
  send_video: bool = False,
  send_copy: bool = False,
) -> dict:
  """Sends the card to a site user (recipient_id) or an email address: the one drawn from the verse and background
  (with the member's own message when given, and then kept on the sender's My cards, replacing editing_card_id when
  given), or the sender's saved card saved_card_id as it was kept, or with send_video the video made of it. send_copy: a copy goes to the sender too.
  Returns {"sent_to": a name or the address typed, "ways": [...], "copied": whether a copy went, "card": the saved card}."""
  email_address = check_recipient(sender["id"], recipient_id, email_address)
  check_limit(sender["id"])
  found, picture = prepare(sender["id"], translation, book, chapter, verse, background_id, saved_card_id, message_html, end_verse, style, align, orientation, position, message_place)
  card = video_card(sender["id"], video_of(sender["id"], saved_card_id)) if send_video else message_cards.save_card(picture)
  sent = deliver(sender, found, card, recipient_id, email_address, send_copy)
  count_send(sender["id"])
  return {**sent, "card": keep_sent(sender, found, background_id, picture, editing_card_id, saved_card_id)}


def video_of(sender_id: int, saved_card_id: int | None) -> int:
  try:
    return card_videos.of_card(sender_id, saved_card_id)
  except card_videos.CardVideoProblem as problem:
    raise CardProblem(str(problem), problem.status_code)


def video_card(sender_id: int, video_id: int) -> message_cards.MessageCard:
  try:
    return card_videos.message_card(sender_id, video_id)
  except card_videos.CardVideoProblem as problem:
    raise CardProblem(str(problem), problem.status_code)


def check_recipient(sender_id: int, recipient_id: int | None, email_address: str | None) -> str:
  """Checks who a card is for: a site user offered to the sender who can be reached (so a card for later is not found
  undeliverable only when it is due), or an email address typed in. Returns the address, trimmed ("" for a site user)."""
  email_address = (email_address or "").strip()
  if (recipient_id is None) == (not email_address):
    raise CardProblem("Choose a site user or type an email address, not both.")
  if email_address and (len(email_address) > EMAIL_LIMIT or not EMAIL_PATTERN.match(email_address)):
    raise CardProblem("That email address does not look right.")
  if recipient_id is not None:
    name = recipient_name(sender_id, recipient_id)
    if not sms.can_reach(recipient_id):
      raise CardProblem(
        f"A card cannot reach {name} through the site: their account has no confirmed email address and no number that "
        "can be texted. Choose To an email address and type their address instead."
      )
  return email_address


def recipient_name(sender_id: int, recipient_id: int) -> str:
  for person in recipients(sender_id):
    if person["id"] == recipient_id:
      return person["name"]
  raise CardProblem("That site user cannot be sent a card.")


def prepare(
  sender_id: int,
  translation: str | None,
  book: int | None,
  chapter: int | None,
  verse: int | None,
  background_id: str | None,
  saved_card_id: int | None = None,
  message_html: str | None = None,
  end_verse: int | None = None,
  style: VerseStyle = VerseStyle(),
  align: str = "center",
  orientation: str = message_cards.DEFAULT_ORIENTATION,
  position: str = message_cards.DEFAULT_POSITION,
  message_place: str | None = None,
) -> tuple[dict, object]:
  """The words (as _find gives them) and the picture of the card to send: the sender's saved card saved_card_id as it
  was kept, else the one drawn from the choices."""
  if saved_card_id is None:
    return _draw(translation, book, chapter, verse, background_id, message_html, end_verse, style, align, sender_id, orientation, position, message_place)
  try:
    kept = saved_cards.get_card(sender_id, saved_card_id)
    picture = saved_cards.open_picture(saved_cards.card_file(sender_id, saved_card_id))
  except saved_cards.SavedCardProblem as problem:
    raise CardProblem(str(problem), problem.status_code)
  return kept_words(kept), picture


def kept_words(kept: dict) -> dict:
  """What a kept card (saved_cards, scheduled_cards) says, as _find gives it."""
  found = {
    "text": kept["words"], "caption": kept["caption"], "reference": kept["reference"], "copyright": kept["copyright"],
    "verse": {key: kept[key] for key in ("translation", "book", "chapter", "verse", "end_verse")},
    "message_html": kept["message_html"], "message_place": kept["message_place"],
  }
  # A YouVersion card keeps no words (only its picture), nor does any card the verse beside its message: they are
  # fetched again for the email and the text.
  missing = "verse_text" if found["message_place"] else "text"
  if not found.get(missing):
    try:
      found[missing] = _find(kept["translation"], kept["book"], kept["chapter"], kept["verse"], kept["end_verse"])["text"]
    except CardProblem:
      found[missing] = ""
  return found


def deliver(sender: dict, found: dict, card, recipient_id: int | None, email_address: str, send_copy: bool = False) -> dict:
  """Sends the card (a message_cards.MessageCard) to a site user, the way they chose, or to an email address. Returns
  {"sent_to": a name or the address, "ways": ["email", "text"], "copied": whether the sender's own copy went (send_copy;
  email_copies.py; only to a confirmed address)}; raises CardProblem when it reached them no way (with
  a status of 500 or more when trying again later may help)."""
  name = recipient_name(sender["id"], recipient_id) if recipient_id is not None else ""
  try:
    settings = load_mail_settings()
  except MailUnavailable:
    settings = None

  def copy_sender(sent_to: str) -> bool:
    address = sender.get("email")
    if not send_copy or not address or not sender.get("email_verified") or settings is None:
      return False
    return email_copies.send(send_email, settings, compose_email(settings, address, found, card, sender), address, f"This is your copy, as it went to {sent_to}.")

  if email_address:
    if settings is None:
      raise CardProblem("Email cannot be sent from this site right now. Please try again later.", 503)
    try:
      send_email(settings, compose_email(settings, email_address, found, card, sender))
    except MailUnavailable as problem:
      logger.error("Verse card not emailed: %s", problem)
      raise CardProblem("The card could not be sent. Please try again later.", 502)
    logger.info("Member %s emailed a verse card to an address", sender["id"])
    return {"sent_to": email_address, "ways": ["email"], "copied": copy_sender(email_address)}

  with connect() as connection:
    row = connection.execute(
      "SELECT email, email_verified_at IS NOT NULL FROM users WHERE id = %s AND disabled_at IS NULL", (recipient_id,)
    ).fetchone()
  address, confirmed = (pii.decrypt(row[0]), row[1]) if row else (None, False)

  def send_the_email():
    if not address or not confirmed or settings is None:
      raise MailUnavailable("no confirmed address or no email here")
    send_email(settings, compose_email(settings, address, found, card, sender))

  if found.get("message_place"):
    # The message first, wherever it stands on the card: a text is cut to fit, and the link opens the verse.
    words = f"{_sender_name(sender)} sent you a card: {found['text']} {found['caption']}: {found['verse_text']}"
    link = verse_link(found["verse"])
  elif found.get("message_html"):
    words, link = f"{_sender_name(sender)} sent you a card: {found['text']}", ""
  else:
    words, link = f"{_sender_name(sender)} sent you a verse: {found['caption']}: {found['text']}", verse_link(found["verse"])
  if card.link:
    link = card.link
  not_sent = f"The card could not be sent to {name}. They may not have a confirmed email address or a number for texts."
  try:
    sent = sms.deliver(recipient_id, send_the_email, words, link, card)
  except Exception as problem:
    logger.error("Verse card to member %s not sent: %s", recipient_id, type(problem).__name__)
    raise CardProblem(not_sent, 502)
  ways = [way for way in ("email", "text") if sent.get(way)]
  if not ways:
    raise CardProblem(not_sent, 502)
  logger.info("Member %s sent a verse card to member %s (%s)", sender["id"], recipient_id, ", ".join(ways))
  return {"sent_to": name, "ways": ways, "copied": copy_sender(name)}


def keep_sent(sender: dict, found: dict, background_id, picture, editing_card_id, saved_card_id) -> dict | None:
  """A card that went is kept on the sender's My cards (a saved card sent again is already there). A failure to
  keep it never undoes the send."""
  try:
    if saved_card_id is not None:
      kept = saved_cards.get_card(sender["id"], saved_card_id)
      kept.pop("file_name", None)
      return kept
    return saved_cards.keep(sender["id"], found, background_id, picture, editing_card_id)
  except Exception as problem:
    logger.error("A sent verse card was not kept: %s", type(problem).__name__)
    return None
