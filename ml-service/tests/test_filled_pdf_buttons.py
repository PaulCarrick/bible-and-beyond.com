"""A filled-in form keeps its own pictures of the answers, so every viewer shows the chosen radio button (2026-12-17)."""

import io

from pypdf import PdfReader
from pypdf.generic import BooleanObject, NameObject
from reportlab.pdfgen import canvas

import api_forms


def _form() -> bytes:
  output = io.BytesIO()
  page = canvas.Canvas(output)
  for number, choice in enumerate(["yes", "no", "no_thank_you"]):
    page.acroForm.radio(name="prayer", value=choice, selected=False, x=72, y=700 - 30 * number, size=14)
  page.acroForm.textfield(name="best_time", x=72, y=560, width=200, height=20)
  page.showPage()
  page.save()
  return output.getvalue()


def test_the_filled_pdf_is_not_redrawn_by_the_viewer_and_has_pictures_of_its_answers(tmp_path, monkeypatch):
  template = tmp_path / "form.pdf"
  template.write_bytes(_form())
  monkeypatch.setattr(api_forms, "get_submission", lambda submission_id: {
    "id": submission_id, "form_id": "test-form", "form_title": "Test", "template_file": "form.pdf",
    "data": {"prayer": "no_thank_you", "best_time": "Evenings"},
  })
  monkeypatch.setattr(api_forms, "template_path", lambda name: tmp_path / name)
  monkeypatch.setattr(api_forms, "get_template", lambda form_id: {"is_public": False})

  content, _name = api_forms.filled_pdf(7)

  reader = PdfReader(io.BytesIO(content))
  assert reader.trailer["/Root"]["/AcroForm"][NameObject("/NeedAppearances")] == BooleanObject(False)
  chosen = []
  for reference in reader.pages[0]["/Annots"]:
    widget = reference.get_object()
    name = widget.get("/T") or widget["/Parent"].get_object().get("/T")
    if name == "best_time":
      assert widget["/AP"]["/N"].get_object().get_data()
      assert b"Evenings" in widget["/AP"]["/N"].get_object().get_data()
    elif widget.get("/AS") not in (None, "/Off"):
      chosen.append(widget["/AS"])
  assert chosen == ["/no_thank_you"]


def test_every_button_value_is_a_pdf_name_so_acrobats_scripts_can_read_it(tmp_path, monkeypatch):
  template = tmp_path / "form.pdf"
  template.write_bytes(_form())
  monkeypatch.setattr(api_forms, "get_submission", lambda submission_id: {
    "id": submission_id, "form_id": "test-form", "form_title": "Test", "template_file": "form.pdf",
    "data": {"prayer": "no_thank_you", "best_time": "Evenings"},
  })
  monkeypatch.setattr(api_forms, "template_path", lambda name: tmp_path / name)
  monkeypatch.setattr(api_forms, "get_template", lambda form_id: {"is_public": False})

  content, _name = api_forms.filled_pdf(7)

  prayer = PdfReader(io.BytesIO(content)).get_fields()["prayer"]
  assert isinstance(prayer["/V"], NameObject) and prayer["/V"] == "/no_thank_you"
