"""A filled-in form whose buttons have no Off picture still draws the chosen radio button (2026-12-17)."""

import io

from pypdf import PdfReader, PdfWriter
from pypdf.generic import NameObject, NullObject, StreamObject
from reportlab.pdfgen import canvas

import api_forms


def _form_with_null_off_pictures() -> bytes:
  output = io.BytesIO()
  page = canvas.Canvas(output)
  for number, choice in enumerate(["yes", "no", "no_thank_you"]):
    page.acroForm.radio(name="prayer", value=choice, selected=False, x=72, y=700 - 30 * number, size=14)
  page.acroForm.checkbox(name="by_email", x=72, y=560, size=14)
  page.showPage()
  page.save()
  writer = PdfWriter(clone_from=PdfReader(io.BytesIO(output.getvalue())))
  for reference in writer.pages[0]["/Annots"]:
    widget = reference.get_object()
    for look in ("/N", "/D"):
      states = widget["/AP"].get(look)
      if states is not None:
        states.get_object()[NameObject("/Off")] = NullObject()
  result = io.BytesIO()
  writer.write(result)
  return result.getvalue()


def test_buttons_without_an_off_picture_get_an_empty_one_and_keep_their_on_pictures():
  writer = PdfWriter(clone_from=PdfReader(io.BytesIO(_form_with_null_off_pictures())))
  writer.update_page_form_field_values(writer.pages[0], {"prayer": "/no_thank_you"}, auto_regenerate=False)
  api_forms._draw_missing_off_states(writer)
  output = io.BytesIO()
  writer.write(output)
  reader = PdfReader(io.BytesIO(output.getvalue()))
  chosen = []
  for reference in reader.pages[0]["/Annots"]:
    widget = reference.get_object()
    states = widget["/AP"]["/N"]
    assert isinstance(states["/Off"].get_object(), StreamObject)
    assert len([state for state in states if state != "/Off"]) == 1
    if widget.get("/AS") not in (None, "/Off"):
      chosen.append(widget["/AS"])
  assert chosen == ["/no_thank_you"]
