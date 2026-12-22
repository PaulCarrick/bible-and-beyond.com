"""The words of a PDF for the tests: those drawn on its pages and those in its fillable fields."""

from io import BytesIO

from pypdf import PdfReader


def field_widgets(pdf: bytes) -> list[dict]:
  """Every form field of the PDF, in the order of its pages."""
  return [annotation.get_object() for page in PdfReader(BytesIO(pdf)).pages for annotation in page.get("/Annots") or []]


def pdf_words(pdf: bytes) -> str:
  """All the words anyone could find in it: the pages' text, then each field's name, tooltip and value."""
  pages = [page.extract_text() for page in PdfReader(BytesIO(pdf)).pages]
  return " ".join(pages + [str(widget.get(key, "")) for widget in field_widgets(pdf) for key in ("/T", "/TU", "/V", "/DV")])
