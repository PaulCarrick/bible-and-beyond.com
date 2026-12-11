"""A PDF's links are kept (the owner's request, 2026-12-11: the songs in a devotional's PDF are Spotify links, and
an upload lost them): when the PDF is read (document_import.py), on the site, and in the daily emails
(subscriptions.compose_email). No database is needed."""

from pathlib import Path

import subscriptions
from document_import import clean_library_html, convert
from sample_documents import make_pdf

SONG = "https://open.spotify.com/track/27uBwOJbW6kHsCbKGukxMK"


def test_a_pdfs_links_are_kept_when_it_is_read(tmp_path):
  path = make_pdf(tmp_path / "links.pdf", [
    ("h1", "December 11"),
    ("p", f'Music for reflection <a href="{SONG}"><i>At the Cross (Love Ran Red)</i></a> by Chris Tomlin. A long '
          'sentence that goes on so the paragraph wraps onto a second line, with <a href="https://example.org/a">a '
          'link that runs across the end of a line of this paragraph</a> and more words.'),
    ("p", 'Prayer with <a href="javascript:alert(1)">no</a> link.'),
  ])
  html = clean_library_html(convert(path, "links.pdf").html)
  assert f'<a href="{SONG}" rel="noopener noreferrer"><em>At the Cross (Love Ran Red)</em></a> by Chris Tomlin.' in html
  assert '<a href="https://example.org/a" rel="noopener noreferrer">a link that runs across the end of a line of this paragraph</a>' in html
  assert "javascript" not in html and "Prayer with no link." in html


def test_the_daily_email_keeps_the_readings_links(monkeypatch):
  monkeypatch.setattr(subscriptions, "get_public_settings", lambda: {"title": "Free Study Bible"})
  monkeypatch.setenv("SITE_URL", "https://freestudy.bible")
  reading = {"title": "December 11", "entries": [{
    "heading": "",
    "text": "Music for reflection At the Cross by Chris Tomlin. Read John 3:16.",
    "html": f'<p>Music for reflection <a href="{SONG}" rel="noopener noreferrer"><em>At the Cross</em></a> by Chris Tomlin. '
            'Read <button type="button" class="reference-link" data-verse="43:3:16">John 3:16</button>, '
            '<a href="/books?book=apostles-creed">the Creed</a>.</p>',
  }]}
  email = subscriptions.compose_email({"from_address": "site@example.org"}, "reader@example.org", "Grace for Every Day", reading, "token", False)
  plain = email.get_body(preferencelist=("plain",)).get_content()
  html = email.get_body(preferencelist=("html",)).get_content()
  assert f"At the Cross ({SONG}) by Chris Tomlin." in plain
  assert "the Creed (https://freestudy.bible/books?book=apostles-creed)" in plain
  assert f'<a href="{SONG}" style="color:#1d3f8a;"><em>At the Cross</em></a>' in html
  assert "<button" not in html and "Read John 3:16," in html
  # The foot with the stop link is still there, once.
  assert html.count(">https://freestudy.bible/?unsubscribe=token</a>") == 1 and plain.count("unsubscribe=token") == 1


def test_a_reading_without_links_is_sent_as_before(monkeypatch):
  monkeypatch.setattr(subscriptions, "get_public_settings", lambda: {"title": "Free Study Bible"})
  reading = {"title": "January 1", "entries": [{"heading": "Morning", "text": "Plain words.", "html": "<p>Plain words.</p>"}]}
  email = subscriptions.compose_email({"from_address": "site@example.org"}, "reader@example.org", "Daily", reading, "token", False)
  assert not email.is_multipart() and "Plain words." in email.get_content()
