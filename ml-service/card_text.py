"""A member's own message on a verse card, drawn as the editor shows it (added 2026-12-04 at the owner's request: "honor
the text in the editor ... I put in bold italic and it didn't show", and "add all the editor controls").

The card maker's editor (frontend RichTextEditor with the full toolbar) gives its own HTML (Quill's: paragraphs,
headings, quotes, code blocks, lists with data-list, and the classes ql-align-*, ql-indent-*, ql-font-*, ql-size-*,
colours as style). parse() reads it into blocks of formatted runs, keeping only what it understands, so nothing else
of the visitor's HTML survives; from those blocks come:
- editor_html(): the HTML that is kept and put back into the editor (Quill's own form, rebuilt, so safe to show);
- email_html(): the same with inline styles and plain list markers, for email programs;
- plain_text(): the words, line by line (texts, My cards, the email's plain part);
- draw(): the message on the card picture, each run in its font, weight, slant, size, colour and highlight, each
  block lined up as chosen, sized as large as fits.
"""

import html
import re
from dataclasses import dataclass, field, replace
from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path

FONTS_FOLDER = Path(__file__).resolve().parent / "fonts"
# The editor's fonts (the card maker's toolbar): the script face is the default, as every card had before.
FONT_FILES = {
  "serif": {(False, False): "DejaVuSerif.ttf", (True, False): "DejaVuSerif-Bold.ttf", (False, True): "DejaVuSerif-Italic.ttf", (True, True): "DejaVuSerif-BoldItalic.ttf"},
  "sans": {(False, False): "DejaVuSans.ttf", (True, False): "DejaVuSans-Bold.ttf", (False, True): "DejaVuSans-Oblique.ttf", (True, True): "DejaVuSans-BoldOblique.ttf"},
  "monospace": {(False, False): "DejaVuSansMono.ttf", (True, False): "DejaVuSansMono-Bold.ttf", (False, True): "DejaVuSansMono-Oblique.ttf", (True, True): "DejaVuSansMono-BoldOblique.ttf"},
}
SCRIPT_FILE = "DancingScript.ttf"
# Dancing Script's weights for ordinary and bold words (the editor shows the same: frontend App.css .card-editor).
SCRIPT_WEIGHTS = (500, 700)
# More fonts (added 2026-12-04 at the owner's request), from Google Fonts, each under the SIL Open Font License
# (fonts/<Name>-OFL.txt): (regular file, italic file or None, whether it is a variable font with a weight axis). A font
# without an italic is slanted, and one without weights is made bold by thickening its strokes.
MORE_FONTS = {
  "great-vibes": ("GreatVibes.ttf", None, False),
  "pacifico": ("Pacifico.ttf", None, False),
  "caveat": ("Caveat.ttf", None, True),
  "playfair": ("PlayfairDisplay.ttf", "PlayfairDisplay-Italic.ttf", True),
  "lora": ("Lora.ttf", "Lora-Italic.ttf", True),
  "montserrat": ("Montserrat.ttf", "Montserrat-Italic.ttf", True),
  "cinzel": ("Cinzel.ttf", None, True),
  "lobster": ("Lobster.ttf", None, False),
}
FONTS = ("serif", "sans", "monospace", *MORE_FONTS)
# How an email names each font (email programs mostly lack them, so each has a fallback).
EMAIL_FONTS = {
  "serif": "Georgia,'Times New Roman',serif",
  "sans": "Helvetica,Arial,sans-serif",
  "monospace": "Menlo,Consolas,monospace",
  "great-vibes": "'Great Vibes',cursive",
  "pacifico": "Pacifico,cursive",
  "caveat": "Caveat,cursive",
  "playfair": "'Playfair Display',Georgia,serif",
  "lora": "Lora,Georgia,serif",
  "montserrat": "Montserrat,Helvetica,Arial,sans-serif",
  "cinzel": "Cinzel,Georgia,serif",
  "lobster": "Lobster,cursive",
}
SIZES = {"small": 0.75, "large": 1.5, "huge": 2.5}
HEADINGS = {"h1": 2.0, "h2": 1.5, "h3": 1.17}
ALIGNS = ("center", "right", "justify")
LISTS = ("bullet", "ordered", "checked", "unchecked")
# The largest size, in pixels, of each size a verse can be given (VerseStyle).
VERSE_SIZES = {"automatic": 112, "small": 40, "medium": 58, "large": 80, "huge": 160}
# How a slanted script word leans (Dancing Script has no italic of its own).
SLANT = 0.22
LINE_SPACING = 1.25
WHITE = (255, 255, 255)
CODE_BACKGROUND, CODE_TEXT = (35, 36, 31), (248, 248, 242)
QUOTE_BAR = (204, 204, 204)

COLOUR = re.compile(r"^\s*(?:#([0-9a-f]{3}|[0-9a-f]{6})|rgba?\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*(?:,\s*[\d.]+\s*)?\))\s*$", re.I)
SAFE_LINK = re.compile(r"^(?:https?://|mailto:)[^\s\"'<>]+$", re.I)
DROPPED_WITH_CONTENT = {"script", "style", "template", "iframe", "object", "noscript", "svg", "math", "head", "title"}


@dataclass(frozen=True)
class Style:
  bold: bool = False
  italic: bool = False
  underline: bool = False
  strike: bool = False
  color: tuple | None = None
  background: tuple | None = None
  font: str | None = None
  size: str | None = None
  script: str | None = None
  link: str | None = None


@dataclass
class Block:
  kind: str = "p"  # p, h1, h2, h3, quote, code
  list_type: str | None = None
  indent: int = 0
  align: str = "left"
  runs: list = field(default_factory=list)  # (text, Style); "\n" is a line break inside the block

  def text(self) -> str:
    return "".join(text for text, _ in self.runs)


@dataclass(frozen=True)
class VerseStyle:
  """How the verse (and its reference) is written on a card: the choices beside the verse in the card maker (added
  2026-12-22 at the owner's request). As it starts, the verse looks as it always did: the script face, bold, white, as
  large as fits. A size is the largest the words are drawn; a verse too long for it is drawn smaller."""

  face: str = "script"
  bold: bool = True
  italic: bool = False
  size: str = "automatic"
  color: str = "#ffffff"

  def problem(self) -> str | None:
    """What is wrong with the choices, fit for the visitor; None when they can be used."""
    if self.face != "script" and self.face not in FONTS:
      return "Choose a font from the list."
    if self.size not in VERSE_SIZES:
      return "Choose a size from the list."
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", self.color):
      return "Choose a color."
    return None


def _colour(value: str | None) -> tuple | None:
  match = COLOUR.match(value or "")
  if not match:
    return None
  if match.group(1):
    digits = match.group(1)
    if len(digits) == 3:
      digits = "".join(character * 2 for character in digits)
    return tuple(int(digits[index:index + 2], 16) for index in (0, 2, 4))
  return tuple(min(255, int(match.group(index))) for index in (2, 3, 4))


def _styles(value: str | None) -> dict:
  found = {}
  for part in (value or "").split(";"):
    name, _, setting = part.partition(":")
    if name.strip():
      found[name.strip().lower()] = setting.strip()
  return found


class _Reader(HTMLParser):
  def __init__(self):
    super().__init__(convert_charrefs=True)
    self.blocks: list[Block] = []
    self.block: Block | None = None
    # Open inline elements: (tag, style before it, whether it is the editor's list marker).
    self.style = Style()
    self.inline: list[tuple[str, Style]] = []
    self.containers: list[str] = []  # blockquote, pre, ul, ol, code-block containers
    self.list_counts: list[str] = []  # ul/ol nesting (for lists written as nested ul/ol)
    self.block_tags: list[str] = []
    self.dropping = 0
    self.skipping_ui = 0

  # --- blocks
  def _start_block(self, kind: str, attributes: dict, list_type: str | None = None) -> None:
    classes = (attributes.get("class") or "").split()
    styles = _styles(attributes.get("style"))
    align = next((name[9:] for name in classes if name.startswith("ql-align-") and name[9:] in ALIGNS), None)
    align = align or (styles.get("text-align") if styles.get("text-align") in ALIGNS else None) or "left"
    indent = next((int(name[10:]) for name in classes if re.fullmatch(r"ql-indent-[1-8]", name)), 0)
    if list_type and not indent and len(self.list_counts) > 1:
      indent = min(8, len(self.list_counts) - 1)
    if "pre" in self.containers or "code" in self.containers:
      kind = "code"
    elif "blockquote" in self.containers and kind == "p":
      kind = "quote"
    if self.block is not None and not self.block.runs:
      self.block.kind, self.block.list_type, self.block.indent, self.block.align = kind, list_type, indent, align
    else:
      self.block = Block(kind, list_type, indent, align)
      self.blocks.append(self.block)

  def _end_block(self) -> None:
    self.block = None

  def _add(self, text: str) -> None:
    if not text:
      return
    if self.block is None:
      self._start_block("p", {})
    if self.block.kind == "code" and "\n" in text and "pre" in self.containers:
      # A <pre> holds its lines as line breaks: each is a code line of its own.
      first, *rest = text.split("\n")
      self._add_run(first)
      for line in rest:
        self.block = Block("code", None, 0, "left")
        self.blocks.append(self.block)
        self._add_run(line)
      return
    self._add_run(" ".join(text.replace(" ", " ").replace("\t", " ").split("\n")) if self.block.kind != "code" else text.replace(" ", " "))

  def _add_run(self, text: str) -> None:
    if not text:
      return
    runs = self.block.runs
    if runs and runs[-1][1] == self.style and runs[-1][0] != "\n":
      runs[-1] = (runs[-1][0] + text, self.style)
    else:
      runs.append((text, self.style))

  # --- the parser's callbacks
  def handle_starttag(self, tag, attributes):
    attributes = dict(attributes)
    if self.dropping or tag in DROPPED_WITH_CONTENT:
      self.dropping += 1 if tag in DROPPED_WITH_CONTENT else 0
      return
    classes = (attributes.get("class") or "").split()
    if "ql-ui" in classes:
      # The editor's own list markers: nothing of the message.
      self.skipping_ui += 1
      self.inline.append((tag, self.style, True))
      return
    if tag in ("p", "h1", "h2", "h3", "h4", "h5", "h6") or (tag == "div" and "ql-code-block-container" not in classes):
      kind = {"h4": "h3", "h5": "h3", "h6": "h3", "div": "code" if "ql-code-block" in classes else "p"}.get(tag, tag)
      self._start_block(kind, attributes)
      self.block_tags.append(tag)
      return
    if tag == "div":
      self.containers.append("code")
      self.block_tags.append("div-container")
      return
    if tag in ("blockquote", "pre"):
      self.containers.append(tag)
      self._start_block("quote" if tag == "blockquote" else "code", attributes)
      return
    if tag in ("ul", "ol"):
      self.list_counts.append("bullet" if tag == "ul" else "ordered")
      return
    if tag == "li":
      list_type = attributes.get("data-list")
      list_type = list_type if list_type in LISTS else (self.list_counts[-1] if self.list_counts else "bullet")
      self._start_block("p", attributes, list_type)
      self.block_tags.append("li")
      return
    if tag == "br":
      if self.block is not None and self.block.runs:
        self.block.runs.append(("\n", self.style))
      return
    self.inline.append((tag, self.style, False))
    classes_styles = _styles(attributes.get("style"))
    changes = {}
    if tag in ("strong", "b"):
      changes["bold"] = True
    elif tag in ("em", "i"):
      changes["italic"] = True
    elif tag == "u":
      changes["underline"] = True
    elif tag in ("s", "strike", "del"):
      changes["strike"] = True
    elif tag in ("sub", "sup"):
      changes["script"] = "sub" if tag == "sub" else "super"
    elif tag == "code":
      changes["font"] = "monospace"
    elif tag == "a" and SAFE_LINK.match(attributes.get("href") or ""):
      changes["link"] = attributes["href"]
    for name in classes:
      if name.startswith("ql-font-") and name[8:] in FONTS:
        changes["font"] = name[8:]
      elif name.startswith("ql-size-") and name[8:] in SIZES:
        changes["size"] = name[8:]
    if _colour(classes_styles.get("color")):
      changes["color"] = _colour(classes_styles["color"])
    if _colour(classes_styles.get("background-color")):
      changes["background"] = _colour(classes_styles["background-color"])
    if changes:
      self.style = replace(self.style, **changes)

  def handle_startendtag(self, tag, attributes):
    if tag == "br":
      self.handle_starttag(tag, attributes)

  def handle_endtag(self, tag):
    if self.dropping:
      if tag in DROPPED_WITH_CONTENT:
        self.dropping -= 1
      return
    if tag in ("p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "div"):
      if self.block_tags:
        opened = self.block_tags.pop()
        if opened == "div-container":
          if "code" in self.containers:
            self.containers.remove("code")
          self.block = None
          return
      self._end_block()
      return
    if tag in ("blockquote", "pre"):
      if tag in self.containers:
        self.containers.reverse()
        self.containers.remove(tag)
        self.containers.reverse()
      self._end_block()
      return
    if tag in ("ul", "ol"):
      if self.list_counts:
        self.list_counts.pop()
      self._end_block()
      return
    for index in range(len(self.inline) - 1, -1, -1):
      if self.inline[index][0] == tag:
        _, before, _ = self.inline[index]
        self.skipping_ui -= sum(1 for entry in self.inline[index:] if entry[2])
        del self.inline[index:]
        self.style = before
        return

  def handle_data(self, data):
    if self.dropping or self.skipping_ui:
      return
    if self.block is None and not data.strip():
      return
    self._add(data)


def parse(message_html: str) -> list[Block]:
  """The blocks of the editor's HTML (only what this module understands)."""
  reader = _Reader()
  reader.feed(message_html or "")
  reader.close()
  blocks = reader.blocks
  for block in blocks:
    # Trailing line breaks are the editor's placeholders of an empty line.
    while block.runs and block.runs[-1][0] == "\n":
      block.runs.pop()
  # The editor ends with an empty line of its own: not part of the message.
  while blocks and not blocks[-1].text().strip():
    blocks.pop()
  while blocks and not blocks[0].text().strip() and blocks[0].kind != "code":
    blocks.pop(0)
  return blocks


# --- plain text ---------------------------------------------------------------------------------------------

def _markers(blocks: list[Block]) -> list[str]:
  """Each block's list marker ("•", "1.", "☐", "☑"; "" for none), numbering ordered lists by level."""
  counts: dict[int, int] = {}
  markers = []
  for block in blocks:
    if block.list_type is None:
      counts.clear()
      markers.append("")
      continue
    for level in [level for level in counts if level > block.indent]:
      del counts[level]
    if block.list_type == "ordered":
      counts[block.indent] = counts.get(block.indent, 0) + 1
      markers.append(f"{counts[block.indent]}.")
    else:
      counts.pop(block.indent, None)
      markers.append({"bullet": "•", "checked": "☑", "unchecked": "☐"}[block.list_type])
  return markers


def plain_text(blocks: list[Block]) -> str:
  lines = []
  for block, marker in zip(blocks, _markers(blocks)):
    text = " ".join(line.strip() for line in block.text().split("\n")) if block.kind != "code" else block.text()
    lines.append(("  " * block.indent) + (f"{marker} " if marker else "") + text.strip("\n"))
  return "\n".join(lines).strip()


# --- HTML ---------------------------------------------------------------------------------------------------

def _hex(colour: tuple) -> str:
  return "#%02x%02x%02x" % colour


def _inline_html(runs: list, email: bool) -> str:
  out = []
  for text, style in runs:
    if text == "\n":
      out.append("<br>")
      continue
    piece = html.escape(text, quote=False)
    if style.script:
      piece = f"<{'sub' if style.script == 'sub' else 'sup'}>{piece}</{'sub' if style.script == 'sub' else 'sup'}>"
    if style.strike:
      piece = f"<s>{piece}</s>"
    if style.underline:
      piece = f"<u>{piece}</u>"
    if style.italic:
      piece = f"<em>{piece}</em>"
    if style.bold:
      piece = f"<strong>{piece}</strong>"
    classes, styles = [], []
    if style.font:
      classes.append(f"ql-font-{style.font}")
      styles.append("font-family:" + EMAIL_FONTS[style.font])
    if style.size:
      classes.append(f"ql-size-{style.size}")
      styles.append(f"font-size:{SIZES[style.size]}em")
    if style.color:
      styles.append(f"color:{_hex(style.color)}")
    if style.background:
      styles.append(f"background-color:{_hex(style.background)}")
    if not email:
      # The editor keeps fonts and sizes as classes, colours as style.
      styles = [part for part in styles if part.startswith(("color", "background"))]
      attributes = (f' class="{" ".join(classes)}"' if classes else "") + (f' style="{";".join(styles)}"' if styles else "")
    else:
      attributes = f' style="{";".join(styles)}"' if styles else ""
    if attributes:
      piece = f"<span{attributes}>{piece}</span>"
    if style.link:
      piece = f'<a href="{html.escape(style.link)}" target="_blank" rel="noopener noreferrer">{piece}</a>'
    out.append(piece)
  return "".join(out)


def editor_html(blocks: list[Block]) -> str:
  """The message as the editor writes it (to keep and to put back into the editor)."""
  out = []
  index = 0
  while index < len(blocks):
    block = blocks[index]
    classes = ([f"ql-align-{block.align}"] if block.align != "left" else []) + ([f"ql-indent-{block.indent}"] if block.indent else [])
    class_attribute = f' class="{" ".join(classes)}"' if classes else ""
    inner = _inline_html(block.runs, False) or "<br>"
    if block.list_type:
      items = []
      while index < len(blocks) and blocks[index].list_type:
        item = blocks[index]
        item_classes = ([f"ql-align-{item.align}"] if item.align != "left" else []) + ([f"ql-indent-{item.indent}"] if item.indent else [])
        item_class = f' class="{" ".join(item_classes)}"' if item_classes else ""
        items.append(f'<li data-list="{item.list_type}"{item_class}>{_inline_html(item.runs, False) or "<br>"}</li>')
        index += 1
      out.append("<ol>" + "".join(items) + "</ol>")
      continue
    if block.kind == "code":
      lines = []
      while index < len(blocks) and blocks[index].kind == "code":
        lines.append(f'<div class="ql-code-block">{html.escape(blocks[index].text()) or "<br>"}</div>')
        index += 1
      out.append('<div class="ql-code-block-container" spellcheck="false">' + "".join(lines) + "</div>")
      continue
    tag = {"quote": "blockquote"}.get(block.kind, block.kind)
    out.append(f"<{tag}{class_attribute}>{inner}</{tag}>")
    index += 1
  return "".join(out)


def email_html(message_html: str) -> str:
  """A kept message as HTML for an email: inline styles, and list markers written out."""
  blocks = parse(message_html)
  out = []
  for block, marker in zip(blocks, _markers(blocks)):
    styles = ["margin:0"]
    if block.align != "left":
      styles.append(f"text-align:{block.align}")
    padding = 3 * block.indent + (1.5 if block.list_type else 0)
    if block.kind == "quote":
      styles.append("border-left:4px solid #ccc;padding-left:16px")
    elif padding:
      styles.append(f"padding-left:{padding}em")
    if block.kind == "code":
      styles.append("font-family:Menlo,Consolas,monospace;background:#23241f;color:#f8f8f2;padding:2px 10px;white-space:pre-wrap")
    tag = block.kind if block.kind in HEADINGS else "p"
    inner = (html.escape(marker) + "&nbsp;" if marker else "") + (_inline_html(block.runs, True) or "&nbsp;")
    out.append(f'<{tag} style="{";".join(styles)}">{inner}</{tag}>')
  return "".join(out)


class MessageProblem(Exception):
  pass


def clean(message_html: str, html_limit: int, text_limit: int) -> dict:
  """The editor's HTML checked and rebuilt: {"html" (to keep), "text" (plain)}."""
  if len(message_html or "") > html_limit:
    raise MessageProblem("The message is too long.")
  blocks = parse(message_html)
  text = plain_text(blocks)
  if not text.strip():
    raise MessageProblem("Please write something for your message.")
  length = sum(len(block.text()) for block in blocks)
  if length > text_limit:
    raise MessageProblem(f"The message is too long ({length:,} characters; at most {text_limit:,}).")
  return {"html": editor_html(blocks), "text": text}


# --- drawing ------------------------------------------------------------------------------------------------

def _weighted(font, weight: int):
  try:
    font.set_variation_by_axes([weight])
  except (OSError, AttributeError):  # a FreeType without variable fonts: the font's own weight
    pass
  return font


@lru_cache(maxsize=256)
def font_for(face: str | None, bold: bool, italic: bool, size: int):
  """The Pillow font for a run, whether its slant must be made (a font with no italic), and how many pixels its
  strokes must be thickened to look bold (a font with no bold; 0 otherwise)."""
  from PIL import ImageFont

  size = max(6, size)
  if face in FONT_FILES:
    return ImageFont.truetype(str(FONTS_FOLDER / FONT_FILES[face][(bold, italic)]), size), False, 0
  if face in MORE_FONTS:
    regular, italic_file, variable = MORE_FONTS[face]
    font = ImageFont.truetype(str(FONTS_FOLDER / (italic_file if italic and italic_file else regular)), size)
    if variable:
      return _weighted(font, 700 if bold else 400), italic and not italic_file, 0
    return font, italic and not italic_file, max(1, round(size / 45)) if bold else 0
  font = ImageFont.truetype(str(FONTS_FOLDER / SCRIPT_FILE), size)
  return _weighted(font, SCRIPT_WEIGHTS[1] if bold else SCRIPT_WEIGHTS[0]), italic, 0


@dataclass
class _Piece:
  text: str
  style: Style
  font: object
  slant: bool
  size: int
  width: float
  colour: tuple
  embolden: int = 0


def _piece(text: str, style: Style, size: int, block: Block) -> _Piece:
  scale = SIZES.get(style.size, 1.0) * (0.6 if style.script else 1.0)
  face = style.font or ("monospace" if block.kind == "code" else None)
  font, slant, embolden = font_for(face, style.bold, style.italic, round(size * scale))
  colour = style.color or (CODE_TEXT if block.kind == "code" else WHITE)
  return _Piece(text, style, font, slant, round(size * scale), font.getlength(text) + 2 * embolden, colour, embolden)


def _layout_block(block: Block, marker: str, base: int, width_room: float) -> list[dict]:
  """The block's lines at base size: each {"pieces": [(x offset, piece)], "width", "height", "ascent", "last"}."""
  size = round(base * HEADINGS.get(block.kind, 1.0))
  # Words: lists of pieces, with the space after them; a "\n" forces a new line.
  words, word, spaces = [], [], []
  for text, style in block.runs:
    if text == "\n":
      if word:
        words.append((word, None))
        word = []
      words.append(("\n", None))
      continue
    for part in re.findall(r" +|[^ ]+", text):
      if part.startswith(" "):
        if block.kind == "code" and not word and (not words or words[-1][0] == "\n"):
          word.append(_piece(part, style, size, block))
          continue
        if word:
          words.append((word, _piece(" ", style, size, block)))
          word = []
      else:
        word.append(_piece(part, style, size, block))
  if word:
    words.append((word, None))

  lines, current, current_width = [], [], 0.0

  def finish(last: bool) -> None:
    nonlocal current, current_width
    pieces, x = [], 0.0
    for index, (word_pieces, space) in enumerate(current):
      for piece in word_pieces:
        pieces.append([x, piece])
        x += piece.width
      if space is not None and index < len(current) - 1:
        pieces.append([x, space])
        x += space.width
    sizes = [piece.size for _, piece in pieces] or [size]
    metrics = [piece.font.getmetrics() for _, piece in pieces] or [font_for(None, False, False, size)[0].getmetrics()]
    lines.append({"pieces": pieces, "width": x, "height": max(sizes) * LINE_SPACING, "ascent": max(m[0] for m in metrics), "descent": max(m[1] for m in metrics), "last": last, "gaps": max(0, len(current) - 1)})
    current, current_width = [], 0.0

  for word_pieces, space in words:
    if word_pieces == "\n":
      finish(True)
      continue
    word_width = sum(piece.width for piece in word_pieces)
    if word_width > width_room:
      # A word longer than the line: cut between letters.
      if current:
        finish(False)
      chunk, chunk_width = [], 0.0
      for piece in word_pieces:
        for character in piece.text:
          letter = _piece(character, piece.style, size, block)
          if chunk and chunk_width + letter.width > width_room:
            current = [(chunk, None)]
            finish(False)
            chunk, chunk_width = [], 0.0
          chunk.append(letter)
          chunk_width += letter.width
      current, current_width = [(chunk, space)], chunk_width + (space.width if space else 0)
      continue
    if current and current_width + word_width > width_room:
      finish(False)
    current.append((word_pieces, space))
    current_width += word_width + (space.width if space else 0)
  finish(True)
  if marker:
    lines[0]["marker"] = _piece(marker, block.runs[0][1] if block.runs else Style(), size, block)
  lines[0]["block_start"] = True
  return lines


def layout(blocks: list[Block], base: int, width: int) -> list[dict]:
  """Every line of the message at base size, with its block, left edge and room."""
  placed = []
  for block, marker in zip(blocks, _markers(blocks)):
    left = 3 * base * block.indent + (1.5 * base if block.list_type else 0) + (0.6 * base if block.kind in ("quote", "code") else 0)
    room = max(base * 2, width - left - (0.4 * base if block.kind == "code" else 0))
    for line in _layout_block(block, marker, base, room):
      line.update(block=block, left=left, room=room)
      placed.append(line)
  return placed


def fit(blocks: list[Block], width: int, height: int, largest: int, smallest: int) -> tuple[int, list[dict]]:
  """The largest base size at which the message fits the box; at the smallest, the lines that fit and "…"."""
  for base in range(largest, smallest - 1, -2):
    lines = layout(blocks, base, width)
    if sum(line["height"] for line in lines) <= height:
      return base, lines
  lines = layout(blocks, smallest, width)
  kept, used = [], 0.0
  for line in lines:
    if used + line["height"] > height:
      break
    kept.append(line)
    used += line["height"]
  if kept and len(kept) < len(lines):
    last = kept[-1]
    ellipsis = _piece("…", last["pieces"][-1][1].style if last["pieces"] else Style(), smallest, last["block"])
    last["pieces"].append([last["width"], ellipsis])
  return smallest, kept


def verse_blocks(text: str, style: VerseStyle, align: str = "center") -> list[Block]:
  """A verse (or its reference) in the style chosen, as blocks to fit and draw."""
  run = Style(
    bold=style.bold, italic=style.italic, color=_colour(style.color), font=None if style.face == "script" else style.face,
  )
  return [Block(align=align, runs=[(" ".join(text.split()), run)])]


def _draw_text(draw, xy, piece: _Piece, outline: tuple, stroke: int) -> None:
  """The piece's words with their outline; a font with no bold is thickened by drawing its strokes wider."""
  extra = piece.embolden
  if not extra:
    draw.text(xy, piece.text, font=piece.font, anchor="ls", fill=piece.colour + (255,), stroke_width=stroke, stroke_fill=outline + (255,))
    return
  draw.text(xy, piece.text, font=piece.font, anchor="ls", fill=outline + (255,), stroke_width=stroke + extra, stroke_fill=outline + (255,))
  draw.text(xy, piece.text, font=piece.font, anchor="ls", fill=piece.colour + (255,), stroke_width=extra, stroke_fill=piece.colour + (255,))


def _text_layer_piece(piece: _Piece, outline: tuple, stroke: int):
  """A slanted (made-italic) piece drawn on its own transparent picture, with the baseline at its 'ascent' row."""
  from PIL import Image, ImageDraw

  ascent, descent = piece.font.getmetrics()
  pad = (stroke + piece.embolden) * 2 + 4
  lean = int((ascent + descent) * SLANT) + pad
  picture = Image.new("RGBA", (int(piece.width) + lean + 2 * pad, ascent + descent + 2 * pad), (0, 0, 0, 0))
  _draw_text(ImageDraw.Draw(picture), (pad, pad + ascent), piece, outline, stroke)
  baseline = pad + ascent
  # Lean the letters right: a row y is moved right by SLANT * (baseline - y).
  leaned = picture.transform(picture.size, Image.Transform.AFFINE, (1, SLANT, -SLANT * baseline, 0, 1, 0), Image.Resampling.BICUBIC)
  return leaned, pad, baseline


def _outline_of(colour: tuple) -> tuple:
  light = (0.2126 * colour[0] + 0.7152 * colour[1] + 0.0722 * colour[2]) / 255
  return (235, 235, 240) if light < 0.35 else (20, 20, 30)


def draw(card, lines: list[dict], top: float, left_margin: int, width: int):
  """Draws the laid-out message on the card (an RGB picture) from top. Returns the picture and where it ended."""
  from PIL import Image, ImageDraw, ImageFilter

  overlay = Image.new("RGBA", card.size, (0, 0, 0, 0))
  under = ImageDraw.Draw(overlay)
  shadow = Image.new("L", card.size, 0)
  shadow_draw = ImageDraw.Draw(shadow)
  texts = []
  y = top
  code_spans, quote_spans = [], []
  for line in lines:
    block = line["block"]
    line_left = left_margin + line["left"]
    extra = 0.0
    spare = line["room"] - line["width"]
    if block.align == "center":
      offset = spare / 2
    elif block.align == "right":
      offset = spare
    else:
      offset = 0.0
      if block.align == "justify" and not line["last"] and line["gaps"]:
        extra = spare / line["gaps"]
    baseline = y + (line["height"] - line["ascent"] - line["descent"]) / 2 + line["ascent"]
    span = (y, y + line["height"])
    if block.kind == "code":
      code_spans.append(span)
    if block.kind == "quote":
      quote_spans.append((line_left, span))
    if line.get("marker"):
      marker = line["marker"]
      if marker.text in ("☑", "☐", "•"):
        marker = replace(marker, font=font_for("sans", False, False, marker.size)[0], slant=False)
        marker.width = marker.font.getlength(marker.text)
      texts.append((line_left + offset - marker.width - 0.3 * marker.size, baseline, marker))
    gap_index = 0
    for x, piece in line["pieces"]:
      if piece.text.strip() == "" and block.align == "justify":
        gap_index += 1
      position = line_left + offset + x + extra * gap_index
      # A raised or lowered piece is drawn at 0.6 of its size: lift it by 0.4, or drop it by 0.2, of the full size.
      lift = -piece.size * 0.4 / 0.6 if piece.style.script == "super" else piece.size * 0.2 / 0.6 if piece.style.script == "sub" else 0
      if piece.style.background:
        under.rectangle((position, span[0], position + piece.width, span[1]), fill=piece.style.background + (255,))
      texts.append((position, baseline + lift, piece))
    y += line["height"]
  # The code blocks' dark boxes and the quotes' bars, under the words.
  draw_under = ImageDraw.Draw(card)
  for start, end in code_spans:
    draw_under.rectangle((left_margin, start, left_margin + width, end), fill=CODE_BACKGROUND)
  for line_left, (start, end) in quote_spans:
    bar = max(4, round((end - start) / 12))
    draw_under.rectangle((line_left - bar * 3, start, line_left - bar * 2, end), fill=QUOTE_BAR)
  card.paste(overlay, (0, 0), overlay)
  overlay = Image.new("RGBA", card.size, (0, 0, 0, 0))
  text_draw = ImageDraw.Draw(overlay)
  for x, baseline, piece in texts:
    if piece.text.strip() == "":
      continue
    stroke = max(2, round(piece.size / 16))
    shadow_draw.text((x + 4, baseline + 6), piece.text, font=piece.font, anchor="ls", fill=255, stroke_width=stroke * 2 + piece.embolden)
  shadow = shadow.filter(ImageFilter.GaussianBlur(10))
  card.paste((0, 0, 0), (0, 0), shadow.point(lambda value: int(value * 0.75)))
  for x, baseline, piece in texts:
    stroke = max(2, round(piece.size / 16))
    outline = _outline_of(piece.colour)
    if piece.text.strip():
      if piece.slant:
        leaned, pad, piece_baseline = _text_layer_piece(piece, outline, stroke)
        overlay.alpha_composite(leaned, (max(0, int(x - pad)), max(0, int(baseline - piece_baseline))))
      else:
        _draw_text(text_draw, (x + piece.embolden, baseline), piece, outline, stroke)
    thickness = max(2, round(piece.size / 18))
    for wanted, height in ((piece.style.underline or bool(piece.style.link), 0.12), (piece.style.strike, -0.3)):
      if wanted:
        line_y = baseline + height * piece.size
        text_draw.rectangle((x, line_y - thickness / 2 - 1, x + piece.width, line_y + thickness / 2 + 1), fill=outline + (255,))
        text_draw.rectangle((x, line_y - thickness / 2, x + piece.width, line_y + thickness / 2), fill=piece.colour + (255,))
  card.paste(overlay, (0, 0), overlay)
  return card, y
