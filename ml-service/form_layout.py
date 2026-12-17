"""The fields of an API form laid out for filling in on the site (My forms, added 2026-12-16 at the owner's request:
"give them the option to download or fill out").

The site shows the form's own fields (api_forms.read_fields) as a web form, in the order they stand on the PDF's
pages: page by page, top to bottom, left to right. Each field gets words to show beside it, the first of:
  1. its tooltip in the PDF (/TU), which Acrobat reads aloud and shows when pointing at the field;
  2. the words printed beside it on the page: to the right of a checkbox ("Medical bill summary ..."), to the left
     of anything else ("Signature*:", "May we contact the payee ...?"), on the same line;
  3. its name made readable ("applicant.full_name" is "Full name").
A field is marked required when the PDF says so (its Ff flag 2), or its words end in "*", unless it is read only (its
Ff flag 1): an office box such as "Case number*" is the church's to fill in, never the member's. A dotted name's first part
gives the section it is listed under ("applicant.full_name" is under "Applicant").
"""

import io
import re

READ_ONLY_FLAG = 1
REQUIRED_FLAG = 2
SAME_LINE_POINTS = 4
FARTHEST_WORD_GAP = 24
MOST_LABEL_CHARACTERS = 300


def readable(name: str) -> str:
  """A field or section name in words: "full_name" is "Full name", "contactPayee" is "Contact payee"."""
  words = re.sub(r"([a-z])([A-Z])", r"\1 \2", name)
  words = re.sub(r"[_\-.]+", " ", words).strip()
  words = re.sub(r"\s+", " ", words)
  return words[:1].upper() + words[1:].lower() if words else name


def _full_name(field) -> str:
  parts = []
  node = field
  seen = 0
  while node is not None and seen < 20:
    node = node.get_object()
    if "/T" in node:
      parts.append(str(node["/T"]))
    node = node.get("/Parent")
    seen += 1
  return ".".join(reversed(parts))


def _inherited(field, key):
  node = field
  for _ in range(20):
    if node is None:
      return None
    node = node.get_object()
    if key in node:
      return node[key]
    node = node.get("/Parent")
  return None


def _widgets(reader) -> dict:
  """{full field name: {page, top, left, right, bottom, tooltip, required, read_only, max_length}} of each field's first widget."""
  found = {}
  for page_number, page in enumerate(reader.pages):
    for annotation in page.get("/Annots") or []:
      widget = annotation.get_object()
      if widget.get("/Subtype") != "/Widget":
        continue
      field = widget if "/T" in widget else widget.get("/Parent")
      if field is None:
        continue
      name = _full_name(field)
      rectangle = [float(value) for value in widget.get("/Rect") or [0, 0, 0, 0]]
      left, bottom, right, top = min(rectangle[0], rectangle[2]), min(rectangle[1], rectangle[3]), \
        max(rectangle[0], rectangle[2]), max(rectangle[1], rectangle[3])
      if name in found:
        continue
      tooltip = _inherited(field, "/TU")
      flags = int(_inherited(field, "/Ff") or 0)
      max_length = _inherited(field, "/MaxLen")
      found[name] = {
        "page": page_number, "top": top, "left": left, "right": right, "bottom": bottom,
        "tooltip": str(tooltip).strip() if tooltip else "", "required": bool(flags & REQUIRED_FLAG),
        "read_only": bool(flags & READ_ONLY_FLAG), "page_height": float(page.mediabox.height),
        "max_length": int(max_length) if max_length else None,
      }
  return found


def _page_words(data: bytes) -> dict:
  """{page number: [words with x0, x1, top, bottom in PDF points from the bottom of the page]}."""
  try:
    import pdfplumber
  except ImportError:
    return {}
  pages = {}
  try:
    with pdfplumber.open(io.BytesIO(data)) as document:
      for number, page in enumerate(document.pages):
        height = float(page.height)
        words = page.extract_words(keep_blank_chars=False, use_text_flow=False)
        pages[number] = [{
          "text": word["text"], "x0": float(word["x0"]), "x1": float(word["x1"]),
          "top": height - float(word["top"]), "bottom": height - float(word["bottom"]),
        } for word in words]
        page.close()
  except Exception:  # a page pdfplumber cannot read only loses its printed words
    return pages
  return pages


def _same_line(word: dict, place: dict) -> bool:
  middle = (word["top"] + word["bottom"]) / 2
  return place["bottom"] - SAME_LINE_POINTS <= middle <= place["top"] + SAME_LINE_POINTS


def _printed_words(words: list[dict], place: dict, to_the_right: bool, other_places: list[dict]) -> str:
  """The words on the field's line, running away from it until a wide gap or another field."""
  line = [word for word in words if _same_line(word, place)]
  if to_the_right:
    line = sorted((word for word in line if word["x0"] >= place["right"] - 1), key=lambda word: word["x0"])
    edge = place["right"]
  else:
    line = sorted((word for word in line if word["x1"] <= place["left"] + 1), key=lambda word: -word["x1"])
    edge = place["left"]
  taken = []
  for word in line:
    gap = word["x0"] - edge if to_the_right else edge - word["x1"]
    if gap > FARTHEST_WORD_GAP and taken or gap > FARTHEST_WORD_GAP * 6:
      break
    between = (edge, word["x0"]) if to_the_right else (word["x1"], edge)
    if any(_same_line_places(other, place) and between[0] < (other["left"] + other["right"]) / 2 < between[1]
           for other in other_places):
      break
    taken.append(word)
    edge = word["x1"] if to_the_right else word["x0"]
  if not to_the_right:
    taken.reverse()
  return " ".join(word["text"] for word in taken)[:MOST_LABEL_CHARACTERS].strip()


def _same_line_places(one: dict, other: dict) -> bool:
  return one is not other and one["page"] == other["page"] and abs(one["top"] - other["top"]) < SAME_LINE_POINTS * 2


def layout(data: bytes, fields: list[dict], leave_out: set[str] = frozenset()) -> list[dict]:
  """The fields to fill in, in page order: each {name, label, type, options, multiline, editable, on_value,
  required, section}."""
  from pypdf import PdfReader

  try:
    reader = PdfReader(io.BytesIO(data))
    places = _widgets(reader)
  except Exception:
    places = {}
  words = _page_words(data) if places else {}
  ordered = []
  for index, field in enumerate(fields):
    name = field["name"]
    if name in leave_out:
      continue
    place = places.get(name)
    label = ""
    required = False
    if place:
      required = place["required"]
      label = place["tooltip"]
      if not label:
        page_places = [other for other in places.values() if other["page"] == place["page"]]
        label = _printed_words(words.get(place["page"], []), place, field["type"] == "checkbox", page_places)
    label = label.strip().rstrip(":").strip()
    if label.endswith("*"):
      required = True
      label = label.rstrip("*").rstrip(":").strip()
    if place and place["read_only"]:
      required = False
    if not label or label.lower() in {option.lower() for option in (field.get("options") or []) + (field.get("labels") or [])}:
      label = readable(name.rsplit(".", 1)[-1])
    section = readable(name.split(".", 1)[0]) if "." in name else ""
    order = (place["page"], -round(place["top"] / SAME_LINE_POINTS), place["left"]) if place else (10 ** 6, 0, index)
    ordered.append((order, index, {
      "name": name, "label": label, "type": field["type"], "options": field.get("options") or [],
      "multiline": bool(field.get("multiline")), "editable": bool(field.get("editable")),
      "on_value": field.get("on_value"), "required": required, "section": section,
      "read_only": bool(place and place["read_only"]),
      "max_length": place["max_length"] if place else None,
    }))
  ordered.sort(key=lambda item: (item[0], item[1]))
  return [item[2] for item in ordered]
