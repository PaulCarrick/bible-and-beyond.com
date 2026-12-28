"""The sign-up sheet PDF of a group for a period (the owner's request, 2026-11-27), modelled on their paper "After
Church Fellowship Time" form: a title, then one block per date with a row per place to fill, and the leader's notes
at the foot.

- The tasks are the group's own (admin_tasks.group_id, migration 075; a task with no group is on no sheet), in their
  sheet order then by name. A date gets a block when any of them falls on it, by each task's own recurrence.
- Blank: each task has as many rows as it expects (expected_occurrences), numbered when more than one ("Baked Goods
  1", "Baked Goods 2").
- Filled in: the people scheduled (admin_scheduled_tasks) with their name, note, email and phone, then blank rows up
  to the number expected; someone not confirmed yet is marked so. A long block runs onto the next page.
- The notes (cleaned HTML from the editor) go at the foot with no label, and are left off when empty.

The title is the group's Description (member_groups.headline, migration 076), else its name. The notes are kept for
next time only when "Save this note" is ticked (save_notes), for this report and group (report_notes, migration 077).
The layout (letter landscape, the yellow Notes and blue Phone columns) is the one the owner approved; since 2026-12-22,
at the owner's request, the leader can choose portrait instead (orientation), the same sheet with narrower columns.
The columns are Name, Email, Phone (Text), Notes (2026-12-28, the owner's request; Notes came after Name before).
Every Name, Email, Phone and Notes is a fillable field (the owner's request, the same day), with nothing of its own
that prints: an empty one is only the line drawn on the page. What is typed prints, and changes that copy only.
- Pages (2026-12-22, the owner's requests): a page with more dates after it says so at its foot (MORE_DATES), in the
  bottom margin, so it takes no room from the rows. "Fit on one page" (fit_one_page) never prints the notes and
  tightens the rows, no further than TIGHTEST, when that is enough for one page; else the rows are as usual. pages() says how many pages a sheet
  will have, and what splits, before it is made: it draws the sheet, so its answer is always the PDF's.
"""

import base64
import re
from datetime import date, timedelta
from html import escape, unescape
from html.parser import HTMLParser
from io import BytesIO
from typing import NamedTuple

from reportlab.lib.colors import HexColor, black
from reportlab.lib.pagesizes import landscape, letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase.pdfdoc import PDFArray, PDFDictionary, PDFName, PDFString
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas
from reportlab.platypus import Frame, Paragraph

import admin_tasks
import planning_center_places
from formatted_text import FormattedTextProblem, clean, one_line
import pii
from search import connect

MARGIN = 0.5 * 72
YELLOW, BLUE, LINE, ORANGE = HexColor("#f4ee98"), HexColor("#b4c6d6"), HexColor("#9a9a9a"), HexColor("#a05a00")


class Layout(NamedTuple):
  """Where things go on a page of one shape, in points: where each column starts, and where its writing line ends (a
  gap before the next column). line_ends holds only the columns shown."""
  width: float
  height: float
  columns: dict
  line_ends: dict


def _layout(orientation: str, hide_contact: bool) -> Layout:
  """Hide emails and phones (2026-11-30, the owner's request, so a sheet put out for others shows no one's address or
  number): no Email or Phone (Text) column, and Notes runs to the end of the line."""
  if orientation == "portrait":
    width, height = letter
    end = width - MARGIN
    columns = {"task": MARGIN + 6, "name": MARGIN + 122, "end": end}
    if hide_contact:
      columns["notes"] = MARGIN + 290
      return Layout(width, height, columns, {"name": columns["notes"] - 12, "notes": end - 4})
    columns |= {"email": MARGIN + 252, "phone": MARGIN + 364, "notes": MARGIN + 462}
    gaps = {"email": 8, "phone": 10, "notes": 14}
  else:
    width, height = landscape(letter)
    end = width - MARGIN
    columns = {"task": MARGIN + 24, "name": MARGIN + 160, "end": end}
    if hide_contact:
      columns["notes"] = MARGIN + 305
      return Layout(width, height, columns, {"name": columns["notes"] - 12, "notes": end - 4})
    columns |= {"email": MARGIN + 305, "phone": MARGIN + 455, "notes": MARGIN + 590}
    gaps = {"email": 12, "phone": 26, "notes": 14}
  return Layout(width, height, columns, {
    "name": columns["email"] - gaps["email"], "email": columns["phone"] - gaps["phone"],
    "phone": columns["notes"] - gaps["notes"], "notes": end - 4,
  })


ORIENTATIONS = ("landscape", "portrait")



class Spacing(NamedTuple):
  """The heights on the sheet, in points: a row, the title to the first date, a date heading to its first row, and a
  date's last row to the next heading."""
  row: float
  title_gap: float
  block_head: float
  block_foot: float


USUAL = Spacing(row=14.5, title_gap=30, block_head=8, block_foot=19)
# As tight as Fit on one page goes: rows of about 4 mm, the least that can still be written on.
TIGHTEST = Spacing(row=11.5, title_gap=24, block_head=6, block_foot=14)
FIT_STEPS = 10
MORE_DATES = "More dates are on the next page"
MORE_DATES_BASE = 22  # in the bottom margin, under the lowest row
MAX_DAYS = 366
# How low the notes may go (the rows keep the half-inch margin).
NOTES_BOTTOM = 0.3 * 72
TITLE_LIMIT = 120
NOTES_LIMIT = 20000


class SheetProblem(Exception):
  """A sheet that cannot be made; the text is fit to show the administrator."""


# --- the data ---------------------------------------------------------------------------------------------

# The notes saved for this report and group (report_notes, migration 077), '' when none.
REPORT = "sign_up_sheet"
_SAVED_NOTES = f"""COALESCE((SELECT n.notes_html FROM report_notes n WHERE n.report = '{REPORT}' AND n.group_id = g.id), '')"""



def _group(connection, group_id: int, owner_uid: int | None) -> dict:
  row = connection.execute(
    f"SELECT id, name, owner_uid, owner_name, headline, {_SAVED_NOTES} FROM member_groups g WHERE id = %s", (group_id,)
  ).fetchone()
  if row is None or (owner_uid is not None and row[2] != owner_uid):
    raise SheetProblem("That group was not found.")
  return {"id": row[0], "name": row[1], "owner_uid": row[2], "owner_name": row[3], "title": row[4] or row[1], "sheet_notes_html": row[5]}


def groups(owner_uid: int | None = None) -> list[dict]:
  """The groups to choose from (one leader's, or everyone's), by name, each with its sheet title (its Description,
  else its name) and its remembered notes."""
  from groups import shown_name

  with connect() as connection:
    rows = connection.execute(
      f"""SELECT id, {shown_name("g")}, owner_uid, owner_name, headline, {_SAVED_NOTES}, kind, hide_from_tasks FROM member_groups g
      WHERE %(owner)s::int IS NULL OR owner_uid = %(owner)s ORDER BY lower(name), id""",
      {"owner": owner_uid},
    ).fetchall()
  # title: the group's Description (headline; migration 076), else its name. kind: 'group' or 'team'.
  # hide_from_tasks: a team the task form leaves out (migration 167).
  return [{"id": row[0], "name": row[1], "owner_uid": row[2], "owner_name": row[3], "title": row[4] or row[1],
           "sheet_notes_html": row[5], "kind": row[6], "hide_from_tasks": row[7]} for row in rows]


def _tasks(connection, group_id: int) -> list[dict]:
  """The group's tasks in the sheet's order, without those ticked "Hide from sign-up sheet" (migration 164). Every
  sheet, the ones sent with reminders and Message a day too, takes its tasks from here."""
  ids = [row[0] for row in connection.execute(
    "SELECT id FROM admin_tasks WHERE group_id = %s AND NOT hide_from_sign_up_sheet ORDER BY sheet_order, lower(name), id",
    (group_id,),
  ).fetchall()]
  tasks = [admin_tasks.get_task(task_id) for task_id in ids]
  for task in tasks:
    task["rule"] = {**task, "first_date": date.fromisoformat(task["first_date"])}
  return tasks


def _people(connection, task_ids: list[int], start: date, end: date) -> dict:
  """The scheduled people by (task id, date): confirmed first, then in the order they were added."""
  rows = connection.execute(
    """SELECT s.task_id, s.on_date, NULLIF(trim(concat_ws(' ', u.first_name, u.last_name)), ''),
              s.note_text, u.email, u.phone, s.confirmed
    FROM admin_scheduled_tasks s JOIN users u ON u.id = s.user_id
    WHERE s.task_id = ANY(%s) AND s.on_date BETWEEN %s AND %s AND u.disabled_at IS NULL
    ORDER BY s.task_id, s.on_date, s.confirmed DESC, s.id""",
    (task_ids, start, end),
  ).fetchall()
  people = {}
  for task_id, day, name, note, email, phone, confirmed in rows:
    # The address and phone are kept encrypted (pii.py); a person with no name is shown by them.
    email, phone = pii.decrypt(email) or "", pii.decrypt(phone) or ""
    name = name or email or phone
    note = " ".join((note or "").split())
    people.setdefault((task_id, day), []).append(
      {"name": name, "notes": note, "email": email, "phone": phone, "confirmed": confirmed}
    )
  # The places imported from Planning Center on these tasks (planning_center_places.py; 2026-12-21), after the
  # site's own of the same task and day.
  for place in planning_center_places.places(connection, task_ids=task_ids, start=start, end=end):
    email, phone = pii.decrypt(place["email"]) or "", pii.decrypt(place["phone"]) or ""
    people.setdefault((place["task_id"], place["on_date"]), []).append(
      {"name": place["name"] or email or phone, "notes": "", "email": email, "phone": phone,
       "confirmed": place["confirmed"]}
    )
  return people


def sheet_dates(tasks: list[dict], start: date, end: date, people: dict | None) -> list[tuple[date, list[dict]]]:
  """Each date in the period that any task falls on, with its rows: {task (the label), name, notes, email, phone,
  confirmed} (only task for a blank row)."""
  dates = []
  day = start
  while day <= end:
    rows = []
    for task in tasks:
      if not admin_tasks.occurs_on(task["rule"], day):
        continue
      filled = (people or {}).get((task["id"], day), [])
      count = max(task["expected_occurrences"] or 1, len(filled))
      for index in range(count):
        label = f"{task['name']} {index + 1}" if count > 1 else task["name"]
        rows.append({"task": label, **(filled[index] if index < len(filled) else {})})
    if rows:
      dates.append((day, rows))
    day += timedelta(days=1)
  return dates


# --- the notes ---------------------------------------------------------------------------------------------


_FONTS = {"georgia": "Times", "times": "Times", "serif": "Times", "courier": "Courier", "monospace": "Courier"}


def _font_family(value: str) -> str:
  lowered = value.lower()
  for key, font in _FONTS.items():
    if key in lowered and not (key == "serif" and "sans" in lowered):
      return font
  return "Helvetica"


class _NotesReader(HTMLParser):
  """Turns the editor's cleaned HTML into reportlab paragraph markup: one entry per paragraph, heading or list point
  (as (markup, kind))."""

  def __init__(self):
    super().__init__(convert_charrefs=True)
    self.blocks: list[tuple[str, str]] = []
    self.current: list[str] = []
    self.kind = "p"
    self.closers: list[str] = []
    self.lists: list[list] = []

  def _flush(self):
    text = "".join(self.current).strip()
    if text and re.sub(r"<[^>]+>", "", text).strip():
      self.blocks.append((text, self.kind))
    self.current = []

  def handle_starttag(self, tag, attrs):
    attrs = dict(attrs)
    if tag in ("p", "h1", "h2", "h3", "h4", "blockquote", "div"):
      self._flush()
      self.kind = tag if tag in ("h1", "h2", "h3", "h4") else "p"
    elif tag in ("ul", "ol"):
      self._flush()
      self.lists.append([tag, 0])
    elif tag == "li":
      self._flush()
      if self.lists:
        self.lists[-1][1] += 1
        bullet = "•" if self.lists[-1][0] == "ul" else f"{self.lists[-1][1]}."
      else:
        bullet = "•"
      self.kind = "li"
      self.current.append(f"{bullet}&nbsp;&nbsp;")
    elif tag == "br":
      self.current.append("<br/>")
    elif tag in ("strong", "b"):
      self.current.append("<b>"); self.closers.append("</b>")
    elif tag in ("em", "i"):
      self.current.append("<i>"); self.closers.append("</i>")
    elif tag == "u":
      self.current.append("<u>"); self.closers.append("</u>")
    elif tag in ("s", "strike", "del"):
      self.current.append("<strike>"); self.closers.append("</strike>")
    elif tag == "a":
      href = attrs.get("href") or ""
      if href.startswith(("http://", "https://", "mailto:")):
        self.current.append(f'<a href="{escape(href)}" color="#1a6ebd">'); self.closers.append("</a>")
      else:
        self.closers.append("")
    elif tag == "span":
      style = attrs.get("style") or ""
      parts = []
      family = re.search(r"font-family:\s*([^;]+)", style)
      size = re.search(r"font-size:\s*(\d+(?:\.\d+)?)px", style)
      colour = re.search(r"(?<!-)color:\s*(#[0-9a-fA-F]{6})", style)
      if family:
        parts.append(f'name="{_font_family(family.group(1))}"')
      if size:
        parts.append(f'size="{round(float(size.group(1)) * 0.75, 1)}"')
      if colour:
        parts.append(f'color="{colour.group(1)}"')
      if parts:
        self.current.append(f"<font {' '.join(parts)}>"); self.closers.append("</font>")
      else:
        self.closers.append("")

  def handle_endtag(self, tag):
    if tag in ("p", "h1", "h2", "h3", "h4", "blockquote", "div", "li"):
      self._flush()
      self.kind = "p"
    elif tag in ("ul", "ol"):
      self._flush()
      if self.lists:
        self.lists.pop()
    elif tag in ("strong", "b", "em", "i", "u", "s", "strike", "del", "a", "span"):
      if self.closers:
        self.current.append(self.closers.pop())

  def handle_data(self, data):
    self.current.append(escape(data, quote=False))

  def close(self):
    super().close()
    self.current.extend(reversed(self.closers))
    self.closers = []
    self._flush()


def notes_paragraphs(html: str) -> list[Paragraph]:
  if not (html or "").strip():
    return []
  reader = _NotesReader()
  reader.feed(html)
  reader.close()
  styles = {
    "p": ParagraphStyle("notes", fontName="Helvetica", fontSize=10, leading=13.5, spaceAfter=5),
    "li": ParagraphStyle("notes-point", fontName="Helvetica", fontSize=10, leading=13.5, spaceAfter=3, leftIndent=14, firstLineIndent=-10),
    "h1": ParagraphStyle("notes-h1", fontName="Helvetica-Bold", fontSize=14, leading=18, spaceAfter=5),
    "h2": ParagraphStyle("notes-h2", fontName="Helvetica-Bold", fontSize=13, leading=17, spaceAfter=5),
    "h3": ParagraphStyle("notes-h3", fontName="Helvetica-Bold", fontSize=11.5, leading=15, spaceAfter=4),
    "h4": ParagraphStyle("notes-h4", fontName="Helvetica-Bold", fontSize=10.5, leading=14, spaceAfter=4),
  }
  paragraphs = []
  for markup, kind in reader.blocks:
    style = styles.get(kind, styles["p"])
    # The line spacing follows the font size chosen in the editor (a span's size): with only smaller or larger text
    # in a paragraph, its lines are spaced for that size rather than for the usual 10 pt (2026-11-27: a note set to
    # "12" in the editor, 9 pt here, kept the 10 pt spacing and still did not fit under the last date).
    sizes = [float(size) for size in re.findall(r'<font [^>]*size="([0-9.]+)"', markup)]
    if sizes and kind in ("p", "li"):
      unsized = re.sub(r'<font [^>]*size="[0-9.]+"[^>]*>.*?</font>', "", markup, flags=re.S)
      largest = max(sizes + ([style.fontSize] if re.sub(r"<[^>]+>|&nbsp;|\s", "", unsized) else []))
      style = ParagraphStyle(f"{style.name}-{largest}", parent=style, fontSize=largest, leading=round(largest * 1.3, 1))
    try:
      paragraphs.append(Paragraph(markup, style))
    except Exception:  # Markup reportlab cannot read: keep the words.
      paragraphs.append(Paragraph(escape(unescape(re.sub(r"<[^>]+>", "", markup))), styles["p"]))
  return paragraphs


# --- drawing -----------------------------------------------------------------------------------------------


def _fit(text: str, font: str, size: float, width: float) -> str:
  """The text cut with … to fit the width."""
  text = text or ""
  if stringWidth(text, font, size) <= width:
    return text
  while text and stringWidth(text + "…", font, size) > width:
    text = text[:-1]
  return text.rstrip() + "…"


def _shrink(text: str, font: str, size: float, smallest: float, width: float) -> tuple[str, float]:
  """The text and its type size: made smaller to fit the width, and cut with … only when the smallest is too wide."""
  text = text or ""
  wide = stringWidth(text, font, size)
  if wide > width:
    size = max(smallest, size * width / wide)
  return _fit(text, font, size, width + 0.01), size


def _pdf_text(text: str) -> str:
  """The text as the inside of a PDF ( ) string, in the encoding of the fields' font; "?" for a letter it lacks."""
  return "".join(f"\\{byte:03o}" for byte in text.encode("pdfdoc", "replace"))


def _day_heading(day: date) -> str:
  return f"{day.strftime('%A, %B')} {day.day}".upper()


# The date heading must end before the Name column (found 2026-12-02: "WEDNESDAY, DECEMBER 2" ran into it).
HEADING_SIZE = 12
SMALLEST_HEADING_SIZE = 10


def _fitted_heading(day: date, continued: bool, room: float) -> tuple[str, float]:
  """The date heading and its type size: in full at 12 pt when it fits, else as small as 10 pt, else with the
  weekday and then the month shortened ("WED, DECEMBER 30", "WED, DEC 30"); the shortest at whatever size fits."""
  after = " (CONTINUED)" if continued else ""
  forms = [
    _day_heading(day),
    f"{day.strftime('%a, %B')} {day.day}".upper(),
    f"{day.strftime('%a, %b')} {day.day}".upper(),
  ]
  for text in forms:
    size = min(HEADING_SIZE, HEADING_SIZE * room / stringWidth(text + after, "Helvetica-Bold", HEADING_SIZE))
    if size >= SMALLEST_HEADING_SIZE:
      return text + after, size
  return forms[-1] + after, max(6.0, size)


class _Sheet:
  def __init__(self, title: str, hide_contact: bool = False, orientation: str = "landscape", spacing: Spacing = USUAL):
    self.layout = _layout(orientation, hide_contact)
    self.buffer = BytesIO()
    self.canvas = canvas.Canvas(self.buffer, pagesize=(self.layout.width, self.layout.height))
    self.canvas.setTitle(title)
    self.title = title
    self.hide_contact = hide_contact
    self.spacing = spacing
    self.fields = 0
    # What pages() tells the leader.
    self.pages = 1
    self.split_dates: list[date] = []
    self.notes_alone = self.notes_split = False
    self.y = self._heading()

  def _heading(self) -> float:
    title, size = _shrink(self.title, "Helvetica-Bold", 16, 10, self.layout.width - 2 * MARGIN)
    self.canvas.setFont("Helvetica-Bold", size)
    self.canvas.drawString(MARGIN, self.layout.height - MARGIN - 6, title)
    return self.layout.height - MARGIN - self.spacing.title_gap

  def new_page(self, more_dates: bool = False):
    if more_dates:
      self.canvas.setFillColor(black)
      self.canvas.setFont("Helvetica-Bold", 10)
      self.canvas.drawCentredString(self.layout.width / 2, MORE_DATES_BASE, MORE_DATES)
    self.canvas.showPage()
    self.pages += 1
    self.y = self._heading()

  def block(self, day: date, rows: list[dict], blank: bool):
    """One date. A block that does not fit goes to the next page; one longer than a page runs on, its heading
    repeated with "(continued)"."""
    spacing = self.spacing
    room_on_new_page = self.layout.height - MARGIN - spacing.title_gap - MARGIN - spacing.block_head - spacing.block_foot - 4
    whole = spacing.row * len(rows) + spacing.block_head + 4
    if self.y - whole < MARGIN and whole <= room_on_new_page:
      self.new_page(more_dates=True)
    continued = False
    while rows:
      fits = max(1, int((self.y - MARGIN - spacing.block_head - 4) // spacing.row))
      if fits < 2 and len(rows) > 1:
        self.new_page(more_dates=True)
        continue
      part, rows = rows[:fits], rows[fits:]
      self._part(day, part, blank, continued)
      continued = True
      if rows:
        if day not in self.split_dates:
          self.split_dates.append(day)
        self.new_page(more_dates=True)

  def _part(self, day: date, rows: list[dict], blank: bool, continued: bool):
    c, y = self.canvas, self.y
    row_height = self.spacing.row
    columns, line_ends = self.layout.columns, self.layout.line_ends
    # The date heading ends before the Name column.
    heading, size = _fitted_heading(day, continued, columns["name"] - 12 - MARGIN)
    c.setFillColor(black)
    c.setFont("Helvetica-Bold", size)
    c.drawString(MARGIN, y, heading)
    c.setStrokeColor(black); c.setLineWidth(0.8)
    c.line(MARGIN, y - 3, max(columns["name"] - 12, MARGIN + stringWidth(heading, "Helvetica-Bold", size)), y - 3)
    c.setFont("Helvetica-Bold", 10)
    labels = {"name": "Name", "notes": "Notes", "email": "Email", "phone": "Phone (Text)"}
    for key in line_ends:
      c.drawString(columns[key], y, labels[key])
    top = y - self.spacing.block_head
    bottom = top - row_height * len(rows) - 4
    c.setFillColor(YELLOW); c.rect(columns["notes"] - 4, bottom, columns["end"] - columns["notes"] + 4, top - bottom, stroke=0, fill=1)
    if not self.hide_contact:
      c.setFillColor(BLUE); c.rect(columns["phone"] - 6, bottom, line_ends["phone"] - columns["phone"] + 10, top - bottom, stroke=0, fill=1)
    c.setFillColor(black)
    for index, row in enumerate(rows):
      base = top - row_height * (index + 1)
      label, size = _shrink(row["task"], "Helvetica-Bold", 9, 7, columns["name"] - columns["task"] - 8)
      c.setFont("Helvetica-Bold", size)
      c.drawString(columns["task"], base + 3, label)
      c.setStrokeColor(LINE); c.setLineWidth(0.5)
      for key, end in line_ends.items():
        c.line(columns[key], base, end, base)
      filled = not blank and bool(row.get("name"))
      mark = filled and not row.get("confirmed")
      for key in line_ends:
        width = line_ends[key] - columns[key] - (46 if key == "name" and mark else 0)
        self._field(columns[key], base, width, (row.get(key) or "") if filled else "",
                    f"{labels[key]}: {row['task']}, {day:%A, %B} {day.day}")
      if mark:
        c.setFont("Helvetica-Oblique", 7); c.setFillColor(ORANGE)
        c.drawRightString(line_ends["name"] - 2, base + 3, "not confirmed")
        c.setFillColor(black)
    self.y = bottom - self.spacing.block_foot

  def _field(self, x: float, base: float, width: float, words: str, tooltip: str):
    """A fillable text field over a line of the sheet. It has no border, background or placeholder, so an empty one
    prints nothing; tooltip is what a PDF reader says of it on screen. Drawn here rather than with reportlab's
    textfield, which cannot set the words on the line nor leave their size to the reader (0: as large as fits)."""
    form = self.canvas.acroForm
    font, font_name = form.makeFont("Helvetica")
    height = self.spacing.row - 1.5
    # As the sheet shows it, made smaller to fit; the field itself always holds every word.
    shown, size = _shrink(words, "Helvetica", min(9.5, height - 2.5), 6.5, width - 4)
    drawing = f"q 0 0 {width:.2f} {height:.2f} re W n BT /{font_name} {size:.2f} Tf 0 g 2 2.5 Td ({_pdf_text(shown)}) Tj ET Q" if shown else ""
    look = form.makeStream(width, height, f"/Tx BMC {drawing} EMC",
                           Resources=PDFDictionary({"Font": PDFDictionary({font_name: font})}))
    self.fields += 1
    field = PDFDictionary({
      "Type": PDFName("Annot"), "Subtype": PDFName("Widget"), "FT": PDFName("Tx"),
      "T": PDFString(f"line_{self.fields}"), "TU": PDFString(tooltip), "V": PDFString(words),
      "DA": PDFString(f"/{font_name} 0 Tf 0 g"), "F": 4,  # 4: printed with the page
      "Rect": PDFArray([x, base + 0.5, x + width, base + 0.5 + height]),
      "P": self.canvas._doc.thisPageRef(), "AP": PDFDictionary({"N": form.getRef(look)}),
    })
    self.canvas._addAnnotation(field)
    form.fields.append(form.getRef(field))

  def notes(self, paragraphs: list[Paragraph]):
    """The notes at the foot: a thin rule, then the paragraphs (no label), running onto more pages if long."""
    if not paragraphs:
      return
    width = self.layout.width - 2 * MARGIN
    # Short notes may use some of the bottom margin, so that they stay on the page with the last date.
    bottom = NOTES_BOTTOM
    total = sum(paragraph.wrap(width, self.layout.height)[1] + paragraph.style.spaceAfter for paragraph in paragraphs)
    room_on_new_page = self.layout.height - MARGIN - self.spacing.title_gap - bottom
    first = paragraphs[0].wrap(width, self.layout.height)[1]
    # Kept together: notes that fit on a page of their own but not here go to the next page whole.
    if self.y - first < bottom or (self.y - total < bottom and total <= room_on_new_page):
      self.new_page()
      self.notes_alone = True
    self.canvas.setStrokeColor(LINE); self.canvas.setLineWidth(0.5)
    self.canvas.line(MARGIN, self.y + 6, self.layout.width - MARGIN, self.y + 6)
    story = list(paragraphs)
    while story:
      frame = Frame(MARGIN, bottom, width, self.y - bottom, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
      frame.addFromList(story, self.canvas)
      if story:
        self.new_page()
        self.notes_split = True

  def finish(self) -> bytes:
    self.canvas.save()
    return self.buffer.getvalue()


# --- the sheet ---------------------------------------------------------------------------------------------


def _day(value, what: str) -> date:
  try:
    return date.fromisoformat(str(value or ""))
  except ValueError as error:
    raise SheetProblem(f"Choose the {what} date.") from error


def day_sheet(group_id: int, day: date) -> tuple[str, bytes]:
  """The group's sign-up sheet for one day, filled in, with Hide emails and phones and the group's saved notes, as
  (file name, PDF): attached to a task's reminder when its notification asks for it (2026-11-30). Raises
  SheetProblem (no group, none of its tasks that day)."""
  with connect() as connection:
    notes = _group(connection, group_id, None)["sheet_notes_html"]
  made = make({"group_id": group_id, "start": day.isoformat(), "end": day.isoformat(), "filled": True,
               "hide_contact": True, "notes": {"html": notes}})
  return made["file_name"], base64.b64decode(made["pdf"])


def _drawn(title: str, dates: list, notes_html: str, blank: bool, hide_contact: bool, orientation: str,
           spacing: Spacing = USUAL) -> _Sheet:
  sheet = _Sheet(title, hide_contact, orientation, spacing)
  for day, rows in dates:
    sheet.block(day, rows, blank)
  sheet.notes(notes_paragraphs(notes_html))
  return sheet


def _drawn_on_one_page(*sheet_of) -> _Sheet | None:
  """The sheet on one page, its rows tightened only as much as that takes; None when even the tightest runs over."""
  if _drawn(*sheet_of, TIGHTEST).pages > 1:
    return None
  for step in range(FIT_STEPS):
    spacing = Spacing(*(usual + (tightest - usual) * step / FIT_STEPS for usual, tightest in zip(USUAL, TIGHTEST)))
    sheet = _drawn(*sheet_of, spacing)
    if sheet.pages == 1:
      return sheet
  return _drawn(*sheet_of, TIGHTEST)


def _without_costly_notes(title: str, dates: list, notes_html: str, *choices) -> tuple[_Sheet, bool]:
  """The usual sheet, and whether its notes were left off: they are when it runs over with them and is one page
  without them."""
  sheet = _drawn(title, dates, notes_html, *choices)
  if sheet.pages > 1 and notes_html:
    without_notes = _drawn(title, dates, "", *choices)
    if without_notes.pages == 1:
      return without_notes, True
  return sheet, False


def _sheet(details: dict, owner_uid: int | None) -> dict:
  """The sheet asked for, drawn (see make): {sheet, title, dates, start, end, filled, group_id, notes_html (as given),
  notes_left_out, too_long_for_one_page, sheet_of}."""
  try:
    group_id = int(details.get("group_id"))
  except (TypeError, ValueError) as error:
    raise SheetProblem("Choose a group.") from error
  start, end = _day(details.get("start"), "first"), _day(details.get("end"), "last")
  if end < start:
    raise SheetProblem("The last date comes before the first.")
  if (end - start).days >= MAX_DAYS:
    raise SheetProblem("Choose a period of a year at most.")
  filled = details.get("filled", True) is not False
  hide_contact = details.get("hide_contact") is True
  orientation = details.get("orientation") or "landscape"
  if orientation not in ORIENTATIONS:
    raise SheetProblem("Choose Portrait or Landscape.")
  try:
    notes = clean(details.get("notes"), "notes", required=False)
  except FormattedTextProblem as problem:
    raise SheetProblem(str(problem)) from problem
  if len(notes["html"]) > NOTES_LIMIT:
    raise SheetProblem("The notes are too long for the sheet.")
  with connect() as connection:
    group = _group(connection, group_id, owner_uid)
    try:
      title = one_line(details.get("title") or group["title"], "title", TITLE_LIMIT)
    except FormattedTextProblem as problem:
      raise SheetProblem(str(problem)) from problem
    tasks = _tasks(connection, group_id)
    if not tasks:
      if connection.execute("SELECT 1 FROM admin_tasks WHERE group_id = %s LIMIT 1", (group_id,)).fetchone():
        raise SheetProblem(f"Every task of the group “{group['name']}” is hidden from the sign-up sheet. Untick Hide from sign-up sheet on a task’s Edit page (Tasks).")
      raise SheetProblem(f"No tasks belong to the group “{group['name']}” yet. Choose the group on each task’s Edit page (Tasks).")
    people = _people(connection, [task["id"] for task in tasks], start, end) if filled else None
  dates = sheet_dates(tasks, start, end, people)
  if not dates:
    raise SheetProblem("None of the group's tasks on the sign-up sheet fall in that period.")
  fit_one_page = details.get("fit_one_page") is True
  # Fit on one page never prints the notes: the rows need the space.
  sheet_of = (title, dates, "" if fit_one_page else notes["html"], not filled, hide_contact, orientation)
  too_long_for_one_page = False
  if fit_one_page:
    sheet, notes_left_out = _drawn_on_one_page(*sheet_of), bool(notes["html"])
    if sheet is None:
      sheet, too_long_for_one_page = _drawn(*sheet_of), True
  else:
    sheet, notes_left_out = _without_costly_notes(*sheet_of)
  return {
    "sheet": sheet, "title": title, "dates": dates, "start": start, "end": end, "filled": filled,
    "group_id": group_id, "notes_html": notes["html"], "orientation": orientation, "sheet_of": sheet_of,
    "notes_left_out": notes_left_out, "too_long_for_one_page": too_long_for_one_page,
  }


def pages(details: dict, owner_uid: int | None = None) -> dict:
  """What the sheet of these details (see make) will be, nothing kept: {pages, split_dates (the dates cut in two, in
  words), notes_left_out (see make), notes_alone (they start a page of their own), notes_split,
  too_long_for_one_page (Fit on one page was asked for and cannot be done), portrait_fits (then, whether portrait
  would do it)}."""
  made = _sheet(details, owner_uid)
  sheet = made["sheet"]
  return {
    "pages": sheet.pages,
    "split_dates": [f"{day:%A, %B} {day.day}" for day in sheet.split_dates],
    "notes_left_out": made["notes_left_out"],
    "notes_alone": sheet.notes_alone,
    "notes_split": sheet.notes_split,
    "too_long_for_one_page": made["too_long_for_one_page"],
    "portrait_fits": made["too_long_for_one_page"] and made["orientation"] == "landscape"
                     and _drawn_on_one_page(*made["sheet_of"][:-1], "portrait") is not None,
  }


def make(details: dict, owner_uid: int | None = None) -> dict:
  """The sheet as {pdf (base64), file_name, dates, title}. details: group_id, start, end (YYYY-MM-DD), filled
  (true for names), hide_contact (true leaves out the Email and Phone columns), orientation (landscape,
  when left out, or portrait), fit_one_page (true leaves the notes off, and tightens the rows when that puts it all on one
  page), notes ({html} or {text}; without fit_one_page left off only when the sheet runs over with them and is one page
  without), save_notes (true keeps the notes for this report and group next time; an empty note then clears them),
  and optionally title (else the group's Description, else its name). owner_uid: only that leader's groups (else any)."""
  made = _sheet(details, owner_uid)
  if details.get("save_notes") is True:
    with connect() as connection:
      connection.execute(
        """INSERT INTO report_notes (report, group_id, notes_html) VALUES (%s, %s, %s)
        ON CONFLICT (report, group_id) DO UPDATE SET notes_html = EXCLUDED.notes_html, updated_at = now()""",
        (REPORT, made["group_id"], made["notes_html"]),
      )
  safe = re.sub(r"[^A-Za-z0-9 .,'()-]+", "", made["title"]).strip() or "Sign-up sheet"
  if len(safe) > 80:
    safe = safe[:80].rsplit(" ", 1)[0].rstrip(" -,")
  file_name = f"{safe} {made['start'].isoformat()} to {made['end'].isoformat()}{'' if made['filled'] else ' (blank)'}.pdf"
  return {"pdf": base64.b64encode(made["sheet"].finish()).decode(), "file_name": file_name,
          "dates": len(made["dates"]), "title": made["title"]}
