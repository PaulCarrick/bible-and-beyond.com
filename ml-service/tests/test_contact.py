"""Tests for the contact form. The email server, Google and drush are faked: nothing is sent."""

import pytest
from fastapi.testclient import TestClient

import contact
from contact import ContactProblem, build_email, check_message, clean_message_html, message_to_text
from main import app

client = TestClient(app)
SETTINGS = {
  "smtp_host": "mail.example.test",
  "smtp_port": 587,
  "smtp_username": "user@example.test",
  "smtp_password": "secret",
  "smtp_authentication": "login",
  "default_domain": "example.test",
  "from_address": "site@example.test",
  "to_address": "owner@example.test",
  "subject": "Contact request",
}
BODY = {"name": "Ann Lee", "email": "ann@example.com", "phone": "", "message": "<p>Hello <strong>there</strong></p>", "recaptcha_token": "token"}


def test_scripts_and_unsafe_links_are_removed_but_formatting_stays():
  cleaned = clean_message_html(
    '<p onclick="x()">Hi <script>alert(1)</script><a href="javascript:alert(1)">bad</a> '
    '<a href="https://example.com/?a=1&b=2">good</a> <em>it</em> <img src=x onerror=y></p>'
  )

  assert "script" not in cleaned and "alert" not in cleaned and "onclick" not in cleaned and "img" not in cleaned
  assert "javascript" not in cleaned
  assert '<a href="https://example.com/?a=1&amp;b=2" rel="noopener noreferrer">good</a>' in cleaned
  assert "<em>it</em>" in cleaned and "bad" in cleaned


def test_plain_text_keeps_lists_and_paragraphs():
  text = message_to_text("<p>One</p><ol><li>a</li><li>b</li></ol><ul><li>c</li></ul><blockquote>q</blockquote>")

  assert text.splitlines()[0] == "One"
  assert "1. a" in text and "2. b" in text and "- c" in text and "q" in text


def test_the_message_is_checked():
  good = check_message(" Ann Lee ", "ann@example.com", " 555 ", "<p>Hi</p>")
  assert good["name"] == "Ann Lee" and good["phone"] == "555" and good["text"] == "Hi"

  for name, email, phone, message, fragment in [
    ("", "ann@example.com", "", "<p>Hi</p>", "full name"),
    ("Ann", "not an email", "", "<p>Hi</p>", "valid email"),
    ("Ann", "ann@example.com\nBcc: x@example.com", "", "<p>Hi</p>", "one line"),
    ("Ann\r\nBcc: x@example.com", "ann@example.com", "", "<p>Hi</p>", "one line"),
    ("Ann", "ann@example.com", "1" * 41, "<p>Hi</p>", "phone"),
    ("Ann", "ann@example.com", "", "<p><br></p>", "enter a message"),
    ("Ann", "ann@example.com", "", "<p>" + "x" * 5001 + "</p>", "5000"),
  ]:
    with pytest.raises(ContactProblem, match=fragment):
      check_message(name, email, phone, message)


def test_the_email_goes_to_the_owner_and_replies_to_the_visitor():
  values = check_message("Ann Lee", "ann@example.com", "555", "<p>Hello</p>")
  email = build_email(SETTINGS, values)

  assert email["To"] == "owner@example.test" and email["From"] == "site@example.test"
  assert email["Subject"] == "Contact request"
  assert "ann@example.com" in email["Reply-To"]
  body = email.get_body(("plain",)).get_content()
  assert "Name: Ann Lee" in body and "Phone: 555" in body and "Hello" in body


@pytest.fixture
def fakes(monkeypatch):
  sent = []
  monkeypatch.setenv("RECAPTCHA_SITE_KEY", "site")
  monkeypatch.setenv("RECAPTCHA_SECRET_KEY", "secret")
  monkeypatch.setattr(contact, "load_mail_settings", lambda: SETTINGS)
  monkeypatch.setattr(contact, "send_email", lambda settings, email: sent.append(email))

  class Response:
    def __init__(self, state):
      self.state = state

    def raise_for_status(self):
      pass

    def json(self):
      return self.state

  state = {"success": True, "action": "contact", "score": 0.9}
  monkeypatch.setattr(contact.httpx, "post", lambda url, data, timeout: Response(state))
  return sent, state


def test_a_good_message_is_sent(fakes):
  sent, _ = fakes

  response = client.post("/contact", json=BODY)

  assert response.status_code == 200 and response.json() == {"sent": True, "copied": False}
  assert len(sent) == 1


def test_nothing_is_sent_when_the_robot_check_fails_or_is_missing(fakes):
  sent, state = fakes

  assert client.post("/contact", json={**BODY, "recaptcha_token": ""}).status_code == 400
  for change in ({"success": False}, {"score": 0.1}, {"action": "login"}, {"score": None}):
    state.update({"success": True, "action": "contact", "score": 0.9})
    state.update(change)
    assert client.post("/contact", json=BODY).status_code == 400
  assert sent == []


def test_the_lowest_score_that_passes_can_be_set(fakes, monkeypatch):
  sent, state = fakes
  state["score"] = 0.3

  assert client.post("/contact", json=BODY).status_code == 400
  monkeypatch.setenv("RECAPTCHA_MINIMUM_SCORE", "0.2")
  assert client.post("/contact", json=BODY).status_code == 200
  assert len(sent) == 1


def test_a_bad_message_is_refused_before_google_is_asked(fakes, monkeypatch):
  def fail(*arguments, **keywords):
    raise AssertionError("Google should not be asked")

  monkeypatch.setattr(contact.httpx, "post", fail)

  assert client.post("/contact", json={**BODY, "email": "nope"}).status_code == 422


def test_the_form_is_unavailable_without_keys(monkeypatch):
  monkeypatch.delenv("RECAPTCHA_SITE_KEY", raising=False)
  monkeypatch.delenv("RECAPTCHA_SECRET_KEY", raising=False)

  assert client.get("/contact-settings").json() == {"recaptcha_site_key": ""}
  assert client.post("/contact", json=BODY).status_code == 503


def test_a_mail_failure_tells_the_visitor_nothing_private(fakes, monkeypatch):
  def fail(settings, email):
    raise contact.MailUnavailable("the message could not be sent: SMTPAuthenticationError")

  monkeypatch.setattr(contact, "send_email", fail)

  response = client.post("/contact", json=BODY)

  assert response.status_code == 502
  assert "SMTP" not in response.text and "secret" not in response.text


def test_the_email_is_sent_over_a_secure_connection_with_the_chosen_sign_in(monkeypatch):
  calls = []

  class FakeConnection:
    def __init__(self, host, port, timeout=None, context=None):
      calls.append(("connect", host, port))
      self.esmtp_features = {}

    def __enter__(self):
      return self

    def __exit__(self, *arguments):
      return False

    def ehlo(self):
      pass

    def has_extn(self, name):
      return name == "starttls"

    def starttls(self, context=None):
      calls.append(("starttls",))

    def login(self, username, password):
      calls.append(("login", username, password, self.esmtp_features.get("auth")))

    def send_message(self, email):
      calls.append(("send", email["To"]))

  monkeypatch.setattr(contact.smtplib, "SMTP", FakeConnection)
  values = check_message("Ann", "ann@example.com", "", "<p>Hi</p>")

  contact.send_email(SETTINGS, build_email(SETTINGS, values))

  assert calls == [
    ("connect", "mail.example.test", 587),
    ("starttls",),
    ("login", "user@example.test", "secret", "LOGIN"),
    ("send", "owner@example.test"),
  ]


def test_no_sign_in_is_tried_when_the_server_needs_none(monkeypatch):
  calls = []

  class FakeConnection:
    def __init__(self, *arguments, **keywords):
      self.esmtp_features = {}

    def __enter__(self):
      return self

    def __exit__(self, *arguments):
      return False

    def ehlo(self):
      pass

    def has_extn(self, name):
      return False

    def login(self, *arguments):
      calls.append("login")

    def send_message(self, email):
      calls.append("send")

  monkeypatch.setattr(contact.smtplib, "SMTP", FakeConnection)
  values = check_message("Ann", "ann@example.com", "", "<p>Hi</p>")

  contact.send_email({**SETTINGS, "smtp_authentication": "none"}, build_email(SETTINGS, values))

  assert calls == ["send"]


def test_outgoing_email_can_be_turned_off(monkeypatch):
  def drush_must_not_run(*arguments, **options):
    raise AssertionError("drush was run")

  monkeypatch.setattr(contact.subprocess, "run", drush_must_not_run)
  monkeypatch.setenv("OUTGOING_EMAIL", "off")

  with pytest.raises(contact.MailUnavailable, match="turned off"):
    contact.load_mail_settings()


# --- the admin editors' fonts, sizes and colours (2026-11-19) -----------------------------------------------


def test_the_admin_cleaner_keeps_only_the_offered_fonts_sizes_and_colours():
  from contact import FormattedCleaner, clean_message_html

  html = (
    '<p><span style="font-family:\'Times New Roman\', Times, serif;font-size:18px;color:#C0392B;background-color:rgb(241, 196, 15)">kept</span>'
    '<span style="font-family:Comic Sans MS;font-size:99px;color:#123456;position:fixed;background:url(x)">plain</span>'
    '<span style="color:#000">short hex</span><span>bare</span></p>'
  )
  assert clean_message_html(html, FormattedCleaner) == (
    '<p><span style="font-family:Times New Roman, Times, serif;font-size:18px;color:#c0392b;background-color:#f1c40f">kept</span>'
    'plain<span style="color:#000000">short hex</span>bare</p>'
  )
  # A script font, with its handwriting fallback.
  assert clean_message_html('<span style="font-family:&quot;Brush Script MT&quot;, cursive">Paul</span>', FormattedCleaner) == (
    '<span style="font-family:Brush Script MT, cursive">Paul</span>'
  )
  # Visitors' text (the default cleaner) never keeps a span or a style.
  assert clean_message_html('<p><span style="color:#c0392b">red</span></p>') == "<p>red</p>"
  # A style cannot break out of its attribute.
  assert clean_message_html('<span style="color:#c0392b&quot; onclick=&quot;x">x</span>', FormattedCleaner) == "x"
  # What the full toolbar's other buttons make (2026-12-05): superscript, subscript, a fourth-level heading.
  assert clean_message_html('<h4>Notes</h4><p>x<sup>2</sup> H<sub>2</sub>O <s>old</s> <code>c</code></p>', FormattedCleaner) == (
    '<h4>Notes</h4><p>x<sup>2</sup> H<sub>2</sub>O <s>old</s> <code>c</code></p>'
  )
  assert clean_message_html('<p>x<sup>2</sup></p>') == "<p>x2</p>"
  # 10px and 11px (about 8pt), added 2026-12-05; 9px is still dropped.
  assert clean_message_html('<span style="font-size:11px">a</span><span style="font-size:10px">b</span><span style="font-size:9px">c</span>', FormattedCleaner) == (
    '<span style="font-size:11px">a</span><span style="font-size:10px">b</span>c'
  )


def test_a_paragraph_whose_words_all_have_one_size_gets_that_size_for_its_line_spacing():
  from contact import FormattedCleaner, clean_message_html

  html = (
    '<p><span style="font-size:11px">All small, </span><a href="https://x.org"><span style="font-size:11px">a link</span></a>'
    '<br><span style="font-size:11px">more.</span></p>'
    '<p><span style="font-size:11px">Mixed</span> plain</p>'
    '<p><span style="font-size:11px">Two</span><span style="font-size:18px">sizes</span></p>'
    '<ul><li><span style="font-size:10px">point</span></li></ul><p>Plain &amp; simple</p>'
  )
  assert clean_message_html(html, FormattedCleaner) == (
    '<p style="font-size:11px"><span style="font-size:11px">All small, </span><a href="https://x.org" rel="noopener noreferrer">'
    '<span style="font-size:11px">a link</span></a><br><span style="font-size:11px">more.</span></p>'
    '<p><span style="font-size:11px">Mixed</span> plain</p>'
    '<p><span style="font-size:11px">Two</span><span style="font-size:18px">sizes</span></p>'
    '<ul><li style="font-size:10px"><span style="font-size:10px">point</span></li></ul><p>Plain &amp; simple</p>'
  )
  # Cleaned again (an edit, a resend), the same; a paragraph's own style is never taken from what is typed.
  once = clean_message_html(html, FormattedCleaner)
  assert clean_message_html(once, FormattedCleaner) == once
  assert clean_message_html('<p style="font-size:99px;color:red">x</p>', FormattedCleaner) == "<p>x</p>"


def test_the_admin_editors_keep_a_short_link_to_this_site_as_its_full_address(monkeypatch):
  from contact import FormattedCleaner, clean_message_html

  monkeypatch.setenv("SITE_URL", "https://cr.example.org/")
  html = '<p><a href="/faq">FAQ</a> <a href="/tutorial#start">video</a> <a href="//elsewhere.example/x">no</a> <a href="/\\evil">no</a></p>'
  assert clean_message_html(html, FormattedCleaner) == (
    '<p><a href="https://cr.example.org/faq" rel="noopener noreferrer">FAQ</a> '
    '<a href="https://cr.example.org/tutorial#start" rel="noopener noreferrer">video</a> no no</p>'
  )
  # Visitors' text still keeps only full addresses.
  assert clean_message_html('<p><a href="/faq">FAQ</a></p>') == "<p>FAQ</p>"


def test_every_email_gets_a_date_and_a_message_id_from_the_senders_domain():
  # Without them Gmail quietly dropped the site's larger emails (2026-12-17).
  email = contact.EmailMessage()
  email["From"] = "Site <site@example.test>"
  email["To"] = "ann@example.com"
  email.set_content("Hi")

  contact.add_identity_headers(email)

  assert email["Date"]
  assert email["Message-ID"].startswith("<") and email["Message-ID"].endswith("@example.test>")

  kept = contact.EmailMessage()
  kept["Message-ID"] = "<one@example.test>"
  kept["Date"] = "Thu, 17 Dec 2026 16:00:00 +0000"
  contact.add_identity_headers(kept)
  assert kept["Message-ID"] == "<one@example.test>"
  assert kept["Date"] == "Thu, 17 Dec 2026 16:00:00 +0000"
