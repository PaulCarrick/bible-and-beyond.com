"""Picture messages ("Send Multimedia Messages", added 2026-11-16 at the owner's request).

A member who ticks Send Multimedia Messages gets the verse a day and the daily devotional as a picture: the
words written over one of the verse a day pictures (verse_images.py), chosen at random, in a large script font
(Dancing Script, SIL Open Font License, fonts/) in white with a dark outline and a soft shadow, so they can be
read over any picture. The picture goes inline in the email, and as an MMS with the text message.

A card is a 1080 × 1350 JPEG (portrait, as phones show pictures; a member's own card may be 1350 × 1080, landscape; well under the 1 MB carriers allow for MMS).
Telnyx fetches an MMS picture from a public address, so each card is saved in the message cards folder
(MESSAGE_CARDS_FOLDER, ml-service/data/message-cards until set) under a random name and served at
/message-card/<name>.jpg; it holds only the verse or reading, never anything about the member, and cards older
than KEEP_DAYS are deleted whenever a new one is made. With no picture in use, or if drawing fails, make_card
gives None and the message goes as before, without a picture.
"""

import logging
import os
import re
import secrets
import time
from dataclasses import dataclass
from pathlib import Path

import card_text
from site_settings import get_public_settings
import verse_images

logger = logging.getLogger("message_cards")

WIDTH, HEIGHT = 1080, 1350
# The shapes of a card (landscape added 2026-12-22 at the owner's request, for Make your own card; every other card is portrait).
ORIENTATIONS = {"portrait": (WIDTH, HEIGHT), "landscape": (HEIGHT, WIDTH)}
DEFAULT_ORIENTATION = "portrait"
# A card on a member's own picture takes the picture's proportions (card_size), its longer side up to this many times
# its shorter side.
LONGEST_SHAPE = 2
# A plain face for a Bible's copyright line (DejaVu Sans, fonts/DejaVu-LICENSE.txt: free to use and pass on), which has
# the ® and © the notices use.
NOTICE_FONT_PATH = Path(__file__).resolve().parent / "fonts" / "DejaVuSans.ttf"
# As small as it can be drawn (the owner's request, 2026-12-04: "as small as possible in plain script", "I don't even care if it's readable").
NOTICE_SIZE, NOTICE_LINE = 12, 16
MARGIN = 90
FONT_PATH = Path(__file__).resolve().parent / "fonts" / "DancingScript.ttf"
# The words start large and shrink until they fit; below the smallest they are cut with "…".
LARGEST_SIZE, SMALLEST_SIZE = 112, 48
LINE_SPACING = 1.22
JPEG_QUALITY = 86
KEEP_DAYS = 7
NAME_PATTERN = re.compile(r"^[A-Za-z0-9_-]{32,64}\.jpg$")
# Between the words of a member's own message (custom_cards.py), where a line of it ends: the card starts a new line
# there. split() never gives a word that is a line break, so it cannot be mistaken for one.
LINE_BREAK = "\n"


@dataclass
class MessageCard:
  path: Path
  url: str
  # The Content-ID the email's HTML uses for it.
  content_id: str
  # The page a video's picture opens (card_videos.py); "" for a picture.
  link: str = ""


def cards_folder() -> Path:
  return Path(os.environ.get("MESSAGE_CARDS_FOLDER") or Path(__file__).resolve().parent / "data" / "message-cards")


def card_file(name: str) -> Path | None:
  """The saved card with that name, or None (a bad name is never looked up)."""
  if not NAME_PATTERN.match(name or ""):
    return None
  path = cards_folder() / name
  return path if path.is_file() else None


# How a card's words are lined up (the card maker's Alignment, the owner's request the same day); the reference under
# them and the site's name stay centred.
ALIGNMENTS = ("center", "left", "right")
# Where the words stand on the card (the owner's request, 2026-12-22, so they can keep clear of what is in the picture):
# "bottom" ends just above the Bible's copyright line and the site's name.
POSITIONS = ("top", "middle", "bottom")
DEFAULT_POSITION = "middle"
# A member's own message may be long (custom_cards.MESSAGE_TEXT_LIMIT), so it may be drawn smaller than a verse.
SMALLEST_MESSAGE_SIZE = 26
# Where a member's own message stands when the card keeps its verse too ("Retain verse", the owner's request,
# 2026-12-23): at the very top or the very bottom of the card. Both share the card, so together they may be drawn smaller still.
MESSAGE_PLACES = ("above", "below")
SMALLEST_SHARED_SIZE = 16


def _font(size: int, bold: bool = True):
  from PIL import ImageFont

  font = ImageFont.truetype(str(FONT_PATH), size)
  try:
    font.set_variation_by_axes([700 if bold else 500])
  except (OSError, AttributeError):  # a FreeType without variable fonts: the font's own weight
    pass
  return font


def _wrap(words: list[str], font, width: int) -> list[str]:
  lines, line = [], ""
  for word in words:
    if word == LINE_BREAK:
      lines.append(line)
      line = ""
      continue
    trial = f"{line} {word}".strip()
    if line and font.getlength(trial) > width:
      lines.append(line)
      line = word
    else:
      line = trial
  if line:
    lines.append(line)
  return lines


def _words(text: str, keep_line_breaks: bool = False) -> list[str]:
  """The words of the text; with keep_line_breaks, a LINE_BREAK where each line of it ends (a blank line gives two,
  so the card keeps the gap)."""
  if not keep_line_breaks:
    return text.split()
  words: list[str] = []
  for number, line in enumerate(text.strip().split("\n")):
    if number:
      words.append(LINE_BREAK)
    words += line.split()
  return words


def fit_text(text: str, width: int, height: int, keep_line_breaks: bool = False,
             smallest: int = SMALLEST_SIZE) -> tuple[int, list[str]]:
  """The largest size (and its lines) at which the words fit the box; at the smallest size, as many words as fit
  followed by "…". keep_line_breaks: the text's own lines start new lines on the card (a member's own message)."""
  words = _words(text, keep_line_breaks)
  for size in range(LARGEST_SIZE, smallest - 1, -2 if smallest < SMALLEST_SIZE else -4):
    font = _font(size)
    lines = _wrap(words, font, width)
    if len(lines) * size * LINE_SPACING <= height and all(font.getlength(line) <= width for line in lines):
      return size, lines
  font = _font(smallest)
  room = max(1, int(height // (smallest * LINE_SPACING)))
  # The most words that fit with "…" after them (a binary search: a long reading has thousands of words).
  fits = lambda count: len(_wrap(words[:count] + ["…"], font, width)) <= room
  low, high = 0, len(words)
  while low < high:
    middle = (low + high + 1) // 2
    if fits(middle):
      low = middle
    else:
      high = middle - 1
  return smallest, _wrap(words[:low] + ["…"], font, width)


def card_size(picture, orientation: str) -> tuple[int, int]:
  """The size of a card that shows the whole picture (the owner's request, 2026-12-22): the picture's own proportions
  when it is of the card's shape (a square picture is of either), the shorter side as on every card. A picture longer
  than LONGEST_SHAPE is cut to that; one of the other shape is cut to the usual size."""
  width, height = ORIENTATIONS[orientation]
  if (picture.width > picture.height) if orientation == "portrait" else (picture.width < picture.height):
    return width, height
  shorter, longer = sorted((picture.width, picture.height))
  length = round(WIDTH * min(longer / shorter, LONGEST_SHAPE))
  return (WIDTH, length) if orientation == "portrait" else (length, WIDTH)


def _cover(picture, width: int, height: int):
  """The picture scaled to cover the card and cut to it, around its middle."""
  from PIL import Image, ImageOps

  picture = ImageOps.exif_transpose(picture).convert("RGB")
  return ImageOps.fit(picture, (width, height), Image.Resampling.LANCZOS, centering=(0.5, 0.5))


def _draw_lines(card, lines: list[tuple[str, object, int]], top: int, align: str = "center") -> int:
  """Draws lines (text, font, line height) from top, centred (or lined up on the left or right margin), white with a
  dark outline over a soft shadow. Returns where the last line ended."""
  from PIL import Image, ImageDraw, ImageFilter

  shadow = Image.new("L", card.size, 0)
  shadow_draw = ImageDraw.Draw(shadow)
  y = top
  placed = []
  for text, font, line_height in lines:
    x = MARGIN if align == "left" else card.width - MARGIN - font.getlength(text) if align == "right" else (card.width - font.getlength(text)) / 2
    placed.append((x, y, text, font))
    stroke = max(2, round(font.size / 16))
    shadow_draw.text((x + 4, y + 6), text, font=font, fill=255, stroke_width=stroke * 2)
    y += line_height
  # The shadow: a blurred dark copy of the words under them, so they stand out from a light picture.
  shadow = shadow.filter(ImageFilter.GaussianBlur(10))
  card.paste((0, 0, 0), (0, 0), shadow.point(lambda value: int(value * 0.75)))
  draw = ImageDraw.Draw(card)
  for x, y_line, text, font in placed:
    stroke = max(2, round(font.size / 16))
    draw.text((x, y_line), text, font=font, fill=(255, 255, 255), stroke_width=stroke, stroke_fill=(20, 20, 30))
  return y


def plain_background():
  """A deep blue background, lighter at the top, for when no verse a day picture is in use."""
  from PIL import Image

  top, bottom = (54, 84, 140), (14, 24, 52)
  column = Image.new("RGB", (1, HEIGHT))
  for y in range(HEIGHT):
    share = y / (HEIGHT - 1)
    column.putpixel((0, y), tuple(round(a + (b - a) * share) for a, b in zip(top, bottom)))
  return column.resize((WIDTH, HEIGHT))


def _height_of(lines: list[dict]) -> float:
  return sum(line["height"] for line in lines)


def _fit_message_and_verse(message_html: str, text: str, caption: str, style: card_text.VerseStyle,
                           width: int, height: int) -> tuple[list[dict], dict, list[dict]]:
  """The lines of a card with both a member's own message and its verse: the message's, the empty line that keeps the
  two apart, and the verse's with its reference under it, both as large as fit together (the verse no larger than its
  style's size). A message too long even at the smallest size is cut, never the verse."""
  message_blocks = card_text.parse(message_html)
  largest_verse = card_text.VERSE_SIZES[style.size]

  def verse_lines(size: int) -> list[dict]:
    verse_size = min(size, largest_verse)
    lines = card_text.layout(card_text.verse_blocks(text, style), verse_size, width)
    # The reference on one line, never larger than the verse.
    _, caption_lines = card_text.fit(
      card_text.verse_blocks(caption, style), width, round(64 * card_text.LINE_SPACING), min(64, verse_size), SMALLEST_SHARED_SIZE,
    )
    return lines + caption_lines

  for size in range(max(LARGEST_SIZE, largest_verse), SMALLEST_SHARED_SIZE - 1, -2):
    gap = card_text.layout([card_text.Block()], round(min(size, LARGEST_SIZE) * 0.6), width)[0]
    verse = verse_lines(size)
    message = card_text.layout(message_blocks, min(size, LARGEST_SIZE), width)
    if _height_of([*message, gap, *verse]) <= height:
      break
  else:
    room = max(0, int(height - _height_of([gap, *verse])))
    _, message = card_text.fit(message_blocks, width, room, SMALLEST_SHARED_SIZE, SMALLEST_SHARED_SIZE)
  return message, gap, verse


def render(background, text: str, caption: str = "", keep_line_breaks: bool = False, copyright: str = "",
           style: card_text.VerseStyle = card_text.VerseStyle(), align: str = "center", message_html: str | None = None,
           orientation: str = DEFAULT_ORIENTATION, shows_whole_picture: bool = False, position: str = DEFAULT_POSITION,
           message_place: str | None = None):
  """The card as a Pillow picture: the background (a file's path, or a Pillow picture) covering it, darkened a
  little, the words as large as fit, the caption (a reference) under them, and the site's name at the foot.
  keep_line_breaks: the text's own lines and blank lines are kept (a member's own message, custom_cards.py); otherwise
  the words run on as one paragraph. copyright: the Bible's copyright line (a YouVersion Bible's, verse_text.py),
  drawn small in a plain face above the site's name. style: how the verse and its reference are written (VerseStyle).
  align: how the words are lined up (ALIGNMENTS); the caption stays centred. message_html: a member's own message as
  the card maker's editor wrote it, drawn with its own formatting (card_text.py) in place of text, style and align.
  orientation: the card's shape (ORIENTATIONS), portrait unless chosen. shows_whole_picture: the card takes the
  proportions of its background when they are of that shape (card_size), so nothing is cut off: a member's own
  picture. position: where the words and the caption stand (POSITIONS). message_place: with message_html, the card keeps
  the verse too (text, caption and style): "above" puts the message at the very top of the card and "below" at the very
  bottom (MESSAGE_PLACES; the owner's rule), and position then places the verse in the room that is left."""
  from PIL import Image, ImageFont

  orientation = orientation if orientation in ORIENTATIONS else DEFAULT_ORIENTATION
  width, height = ORIENTATIONS[orientation]
  if isinstance(background, Image.Image):
    card = _cover(background, width, height)
  else:
    with Image.open(background) as picture:
      picture.load()
      if shows_whole_picture:
        width, height = card_size(picture, orientation)
      card = _cover(picture, width, height)
  # A gentle dark veil over the whole picture, so white words read on light pictures too.
  card = Image.blend(card, Image.new("RGB", card.size, (0, 0, 0)), 0.28)

  caption_font = _font(64)
  footer_font = _font(40, bold=False)
  caption_height = round(64 * 1.6) if caption else 0
  # The copyright line, in a plain small face (a script face is hard to read that small), wrapped to the card.
  notice_font = ImageFont.truetype(str(NOTICE_FONT_PATH), NOTICE_SIZE) if copyright else None
  notice_lines = _wrap(copyright.split(), notice_font, width - 2 * MARGIN)[:3] if copyright else []
  notice_height = len(notice_lines) * NOTICE_LINE + (12 if notice_lines else 0)
  room = height - 2 * MARGIN - caption_height - 80 - notice_height

  def top_of(block: float) -> int:
    """Where the words start, for a block of that height (with the caption)."""
    if position == "top":
      return MARGIN
    if position == "bottom":
      return max(MARGIN, int(height - MARGIN - 80 - notice_height - block))
    return max(MARGIN, int((height - 80 - notice_height - block) // 2))

  def draw_foot(card) -> None:
    """The Bible's copyright line and the site's name."""
    if notice_lines:
      _draw_lines(card, [(line, notice_font, NOTICE_LINE) for line in notice_lines], height - MARGIN - 40 - notice_height)
    _draw_lines(card, [(get_public_settings()["title"], footer_font, 40)], height - MARGIN + 10 - 40)

  if message_html and message_place:
    whole_room = room + caption_height
    message, gap, verse = _fit_message_and_verse(message_html, text, caption, style, width - 2 * MARGIN, whole_room)
    message_height, verse_height = _height_of(message), _height_of(verse)
    # The verse where its position asks, but clear of the message.
    if message_place == "above":
      verse_top = max(top_of(verse_height), MARGIN + message_height + gap["height"])
      gap["height"] = verse_top - MARGIN - message_height
      lines, top = [*message, gap, *verse], MARGIN
    else:
      message_top = MARGIN + whole_room - message_height
      top = max(MARGIN, min(top_of(verse_height), message_top - gap["height"] - verse_height))
      gap["height"] = message_top - top - verse_height
      lines = [*verse, gap, *message]
    card, _ = card_text.draw(card, lines, top, MARGIN, width - 2 * MARGIN)
    draw_foot(card)
    return card
  is_styled = style != card_text.VerseStyle()
  if message_html or is_styled:
    if message_html:
      blocks, largest = card_text.parse(message_html), LARGEST_SIZE
    else:
      blocks, largest = card_text.verse_blocks(text, style, align), card_text.VERSE_SIZES[style.size]
    message_size, message_lines = card_text.fit(blocks, width - 2 * MARGIN, room, largest, SMALLEST_MESSAGE_SIZE)
    block = sum(line["height"] for line in message_lines) + caption_height
    card, words_end = card_text.draw(card, message_lines, top_of(block), MARGIN, width - 2 * MARGIN)
    if caption:
      # The reference in the verse's style, on one line (a wide font is drawn smaller to keep it there), never larger
      # than the verse.
      _, caption_lines = card_text.fit(
        card_text.verse_blocks(caption, style), width - 2 * MARGIN, round(64 * card_text.LINE_SPACING), min(64, message_size), SMALLEST_MESSAGE_SIZE,
      )
      card, _ = card_text.draw(card, caption_lines, words_end + round(64 * 0.35), MARGIN, width - 2 * MARGIN)
    draw_foot(card)
    return card
  size, lines = fit_text(
    text, width - 2 * MARGIN, room, keep_line_breaks, SMALLEST_MESSAGE_SIZE if keep_line_breaks else SMALLEST_SIZE,
  )
  font = _font(size)
  line_height = round(size * LINE_SPACING)
  block = len(lines) * line_height + caption_height
  words_end = _draw_lines(card, [(line, font, line_height) for line in lines], top_of(block), align if align in ALIGNMENTS else "center")
  if caption:
    _draw_lines(card, [(caption, caption_font, 64)], words_end + round(64 * 0.6))
  draw_foot(card)
  return card


def card_from_name(name: str) -> MessageCard | None:
  """A card saved earlier (a group's preview), to send; None when it is gone (older than KEEP_DAYS) or the name
  is not one of ours."""
  path = card_file(name)
  if path is None:
    return None
  return MessageCard(path, site_address(f"/api/message-card/{name}"), f"card-{name[:16]}@bible-and-beyond")


def data_address(card: MessageCard) -> str:
  """The card as a data: address, to show it in a page."""
  import base64

  return "data:image/jpeg;base64," + base64.b64encode(card.path.read_bytes()).decode()


def remove_old_cards(now: float | None = None) -> int:
  """Deletes cards older than KEEP_DAYS. Returns how many."""
  limit = (now or time.time()) - KEEP_DAYS * 24 * 60 * 60
  removed = 0
  for path in cards_folder().glob("*.jpg"):
    try:
      if path.stat().st_mtime < limit:
        path.unlink()
        removed += 1
    except OSError:
      pass
  return removed


def site_address(path: str) -> str:
  return os.environ.get("SITE_URL", "https://freestudy.bible").rstrip("/") + path


def created_by() -> str:
  """The line that ends every verse we send, the verse a day and the cards members make (the owner's request,
  2026-11-26): "Created by Free Study Bible (https://freestudy.bible)". In the HTML version the address is a link
  (paragraphs_html)."""
  return f"Created by {get_public_settings()['title']} ({site_address('')})"


def make_card(text: str, caption: str = "", chooser=None, plain_if_none: bool = False, copyright: str = "") -> MessageCard | None:
  """Draws a card over a picture chosen at random and saves it. None when there is no picture in use (unless
  plain_if_none: then on the plain deep-blue background) or the drawing fails (logged; the message then goes
  without a picture)."""
  try:
    chosen = verse_images.random_image(chooser) if chooser else verse_images.random_image()
    if chosen is None and not plain_if_none:
      return None
    background = chosen[1] if chosen else plain_background()
    return save_card(render(background, text, caption, copyright=copyright))
  except Exception as problem:
    logger.error("Message card not made: %s", type(problem).__name__)
    return None


def save_card(card) -> MessageCard:
  """Saves a drawn card (a Pillow picture) under a random name, so an email can carry it and a text (MMS) can
  fetch it from its public address. Cards are deleted after KEEP_DAYS."""
  folder = cards_folder()
  folder.mkdir(parents=True, exist_ok=True)
  remove_old_cards()
  name = secrets.token_urlsafe(24) + ".jpg"
  temporary = folder / f".{name}.new"
  card.save(temporary, "JPEG", quality=JPEG_QUALITY, optimize=True, progressive=True)
  os.chmod(temporary, 0o644)
  os.replace(temporary, folder / name)
  return MessageCard(folder / name, site_address(f"/api/message-card/{name}"), f"card-{name[:16]}@bible-and-beyond")


# --- the email ----------------------------------------------------------------------------------------------


WEB_ADDRESS = re.compile(r"https?://[^\s<>\"]+")


def _linked(text: str) -> str:
  """Plain text as HTML, with every web address in it a link."""
  from html import escape

  parts, start = [], 0
  for found in WEB_ADDRESS.finditer(text):
    address = found.group(0).rstrip(".,)")
    parts += [escape(text[start:found.start()]), f'<a href="{escape(address)}">{escape(address)}</a>']
    start = found.start() + len(address)
  return "".join(parts + [escape(text[start:])])


PARAGRAPH_BREAK = re.compile(r"\n\s*\n")
TEXT_STYLE = "margin:0 0 14px;font-size:16px;line-height:1.55;"


def paragraphs_html(text: str) -> str:
  """Plain text as paragraphs of HTML (the owner's request, 2026-11-17: the text under the picture was one block
  with no breaks in some mail programs, which ignore white-space). A blank line starts a paragraph and a single line
  break is kept; a short line in capitals (MORNING, EVENING) becomes a heading; the "--" signature and what follows it
  are smaller and grey. Web addresses are links."""
  html_parts = []
  in_footer = False
  for block in PARAGRAPH_BREAK.split(text.strip()):
    lines = [line.rstrip() for line in block.strip("\n").split("\n")]
    if not any(line.strip() for line in lines):
      continue
    if lines[0].strip() == "--":
      in_footer = True
      lines = lines[1:]
      if not lines:
        continue
    joined = "<br>".join(_linked(line) for line in lines)
    plain = " ".join(line.strip() for line in lines)
    if in_footer:
      html_parts.append(f'<p style="margin:0 0 6px;font-size:13px;line-height:1.5;color:#666;">{joined}</p>')
    elif len(lines) == 1 and len(plain) <= 40 and plain.upper() == plain and any(character.isalpha() for character in plain):
      html_parts.append(f'<h3 style="margin:22px 0 8px;font-size:15px;letter-spacing:0.08em;">{joined}</h3>')
    else:
      html_parts.append(f'<p style="{TEXT_STYLE}">{joined}</p>')
  if in_footer:
    # A line between the message and the signature.
    first_footer = next((index for index, part in enumerate(html_parts) if "color:#666" in part), None)
    if first_footer is not None:
      html_parts.insert(first_footer, '<hr style="border:0;border-top:1px solid #ddd;margin:24px 0 12px;">')
  return "\n".join(html_parts)


def linked_lines_html(lines: list[str], link: str | None) -> str:
  """A verse and its reference as links to the verse on the site."""
  from html import escape

  return "".join(
    f'<p style="margin:0 0 4px;font-size:18px;"><a href="{escape(link)}" style="color:#1d3f8a;">{escape(line)}</a></p>'
    for line in lines
    if line.strip() and link
  )


def attach_to_email(
  email,
  card: MessageCard | None,
  alternative_text: str = "",
  link: str | None = None,
  linked_lines: int = 0,
  lead_html: str | None = None,
) -> None:
  """Adds an HTML version to a plain-text email (set_content already called), the plain part kept for mail
  programs that want it. With a card, the picture comes first (inline, cid:). With a link, the picture and the
  first linked_lines lines of the text (the verse and its reference) are links to it (the owner's request,
  2026-11-16: the verse a link to the verse on the site); a video's picture opens its page instead. Every web address in the rest is a link too.
  lead_html: HTML already cleaned that takes the place of those first linked_lines lines (a member's own message
  on a verse card, with its formatting)."""
  from html import escape

  lines = email.get_content().split("\n")
  lead, rest = lines[:linked_lines], "\n".join(lines[linked_lines:])
  picture = ""
  if card is not None:
    picture = (
      f'<img src="cid:{card.content_id}" alt="{escape(alternative_text)}" width="540" '
      'style="max-width:100%;height:auto;border-radius:8px;border:0;">'
    )
    if card.link or link:
      picture = f'<a href="{escape(card.link or link)}">{picture}</a>'
    picture = f"<p>{picture}</p>"
  if lead_html is None:
    lead_html = linked_lines_html(lead, link)
  email.add_alternative(
    f"""<!doctype html><html><head><meta charset="utf-8"></head><body style="margin:0;padding:16px;font-family:Georgia,serif;">
{picture}{lead_html}<div style="max-width:640px;">{paragraphs_html(rest)}</div>
</body></html>""",
    subtype="html",
  )
  if card is not None:
    html_part = email.get_payload()[-1]
    html_part.add_related(card.path.read_bytes(), "image", "jpeg", cid=f"<{card.content_id}>", filename="verse.jpg")


def attach_card_file(email, card: MessageCard, alternative_text: str = "") -> None:
  """A member's saved verse card attached to a group message (saved_cards.py; 2026-11-26): shown in the email's
  HTML (cid:, above the words; an HTML version is made when the message had none) and attached as a JPEG they can
  save. A video's picture (card.link) links to the page that plays it instead, and nothing is attached."""
  import re
  from html import escape

  if not email.is_multipart():
    attach_to_email(email, card, alternative_text, link=card.link or None)
  else:
    html_part = email.get_body(preferencelist=("html",))
    picture = (
      f'<img src="cid:{card.content_id}" alt="{escape(alternative_text[:300])}" width="540" '
      'style="max-width:100%;height:auto;border-radius:8px;border:0;">'
    )
    if card.link:
      picture = f'<a href="{escape(card.link)}">{picture}</a>'
    picture = f"<p>{picture}</p>"
    content, found = re.subn(r"(<body[^>]*>)", lambda match: match.group(1) + picture, html_part.get_content(), count=1)
    html_part.set_content(content if found else picture + content, subtype="html")
    html_part.add_related(card.path.read_bytes(), "image", "jpeg", cid=f"<{card.content_id}>", filename="verse.jpg")
  if not card.link:
    email.add_attachment(card.path.read_bytes(), maintype="image", subtype="jpeg", filename="verse-card.jpg")


# --- what goes on the card ---------------------------------------------------------------------------------

REFERENCE_LINE = re.compile(r"^[1-3]?\s?[A-Z][A-Za-z. ]+\s\d+:\d+(?:[-–,]\s?\d+)*\.?$")
# A verse with its reference at the end of the same paragraph, as the daily devotionals write it:
#   Daily Light                    Fellow citizens with the saints.—EPH. 2:19.
#   Daily Strength for Daily Needs  Love is of God ... knoweth God — I John 4:7
#   Faith's Checkbook               "No weapon ... shalt condemn" Isa. 54:17
#   Streams in the Desert           “Be ready in the morning ... with thee.” (Exod. 34:2, 3.)
TRAILING_REFERENCE = re.compile(
  r"^(.*?\S)\s*(?:—\s*|\s)\(?((?:(?:[1-3]|I{1,3})\s?)?[A-Za-z]+\.?\s\d+:\d+(?:\s?[-–,]\s?\d+)*)\.?\)?\.?$",
  re.DOTALL,
)


def devotional_words(reading: dict, entry_index: int = 0) -> tuple[str, str]:
  """The words and caption for a devotional reading's card: its opening verse and reference when it starts with
  one (Morning and Evening, Daily Light), else its opening paragraph and the reading's title. entry_index picks
  the evening reading of a day that has two."""
  entry = reading["entries"][entry_index]
  paragraphs = [paragraph.strip() for paragraph in entry["text"].split("\n\n") if paragraph.strip()]
  if len(paragraphs) >= 2 and REFERENCE_LINE.match(paragraphs[1]):
    return paragraphs[0], paragraphs[1].rstrip(".")
  # Daily Light: "Fellow citizens with the saints.—EPH. 2:19." on one line.
  joined = TRAILING_REFERENCE.match(paragraphs[0]) if paragraphs else None
  if joined:
    # "EPH. 2:19" as "Eph. 2:19"; "I John 4:7" stays.
    reference = " ".join(
      word.capitalize() if len(word.rstrip(".")) > 1 and word.rstrip(".").isalpha() and word.isupper() else word
      for word in joined.group(2).split(" ")
    )
    return joined.group(1), reference
  first = paragraphs[0] if paragraphs else reading["title"]
  if len(first) > 400:
    first = first[:400].rsplit(" ", 1)[0] + "…"
  return first, reading["title"]
