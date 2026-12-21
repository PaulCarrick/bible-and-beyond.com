"""Tests for branding by site address (site_brands.py, GET /site-settings?site=, GET /site-icon?site=, the tool).
conftest.py gives each test its own icons folder. Only the test's own markers (test-brand-...) are touched."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import site_brands
import site_icons
from main import app
from search import connect
from site_brands import BrandProblem

client = TestClient(app)
SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "manage_site_brands.py"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40


@pytest.fixture(autouse=True)
def no_test_brands():
  def clear():
    with connect() as connection:
      connection.execute("DELETE FROM site_brands WHERE marker LIKE 'test-brand-%%'")
  clear()
  yield
  clear()


def test_a_brand_changes_the_name_tagline_footer_and_welcome_only_for_its_marker():
  plain = client.get("/site-settings").json()
  assert plain["site"] is None and plain["tagline"] is None

  site_brands.create_brand({
    "marker": "test-brand-community", "addresses": "community.orcas.church  www.community.orcas.church",
    "title": "Orcas Church Community", "tagline": "Together in the Word", "copyright": "© Orcas Church",
    "welcome": {"html": "<p>Welcome to <b>our</b> community.</p><script>alert(1)</script>"},
  }, "Paul")
  branded = client.get("/site-settings", params={"site": "test-brand-community"}).json()
  assert branded["site"] == "test-brand-community"
  assert branded["title"] == "Orcas Church Community"
  assert branded["tagline"] == "Together in the Word"
  assert branded["copyright"] == "© Orcas Church"
  assert "our" in branded["welcome_html"] and "script" not in branded["welcome_html"]

  # Without the marker, or with one no brand has, nothing changes.
  assert client.get("/site-settings").json()["title"] == plain["title"]
  unknown = client.get("/site-settings", params={"site": "nobody"}).json()
  assert unknown["site"] is None and unknown["title"] == plain["title"]
  assert client.get("/site-settings", params={"site": "Not A Marker!"}).json()["site"] is None


def test_what_a_brand_leaves_empty_is_the_sites_own_with_its_name_changed():
  plain = client.get("/site-settings").json()
  site_brands.create_brand({"marker": "test-brand-bible", "title": "Orcas Church", "tagline": " ", "copyright": ""},
                           "Paul")
  branded = client.get("/site-settings", params={"site": "test-brand-bible"}).json()
  assert branded["tagline"] is None
  assert branded["copyright"] == plain["copyright"]
  if plain["title"] in plain["welcome_html"]:
    assert "Orcas Church" in branded["welcome_html"] and plain["title"] not in branded["welcome_html"]
  assert branded["header_icon"] == plain["header_icon"] and branded["tab_icon"] == plain["tab_icon"]


def test_a_brands_icons_are_its_own_and_go_with_it(tmp_path):
  site_brands.create_brand({"marker": "test-brand-icons", "title": "Orcas Church"}, "Paul")
  (tmp_path / "logo.png").write_bytes(PNG)
  site_icons.save("header", tmp_path / "logo.png", "logo.png", brand="test-brand-icons")

  branded = client.get("/site-settings", params={"site": "test-brand-icons"}).json()
  assert branded["header_icon"].startswith("/site-icon/header?site=test-brand-icons&v=")
  assert branded["tab_icon"] is None
  assert client.get("/site-settings").json()["header_icon"] is None
  icon = client.get("/site-icon/header", params={"site": "test-brand-icons"})
  assert icon.status_code == 200 and icon.content == PNG
  assert client.get("/site-icon/header").status_code == 404
  assert client.get("/site-icon/header", params={"site": "../etc"}).status_code == 404

  site_brands.delete_brand("test-brand-icons")
  assert not site_icons.folder_for("test-brand-icons").exists()
  assert client.get("/site-icon/header", params={"site": "test-brand-icons"}).status_code == 404


def test_bad_brands_are_refused():
  with pytest.raises(BrandProblem, match="marker"):
    site_brands.create_brand({"marker": "Has Spaces", "title": "X"}, "Paul")
  with pytest.raises(BrandProblem, match="name shown"):
    site_brands.create_brand({"marker": "test-brand-empty", "title": "  "}, "Paul")
  with pytest.raises(BrandProblem, match="at most"):
    site_brands.create_brand({"marker": "test-brand-long", "title": "x" * 61}, "Paul")
  site_brands.create_brand({"marker": "test-brand-twice", "title": "One"}, "Paul")
  with pytest.raises(BrandProblem, match="already used"):
    site_brands.create_brand({"marker": "test-brand-twice", "title": "Two"}, "Paul")
  with pytest.raises(BrandProblem, match="not found"):
    site_brands.update_brand("test-brand-missing", {"title": "X"})


def test_the_tool_adds_changes_and_deletes_a_brand_with_its_icons(tmp_path):
  environment = {**os.environ}

  def tool(*arguments, details=None):
    result = subprocess.run(
      [sys.executable, str(SCRIPT), *arguments], input=json.dumps(details or {}), capture_output=True, text=True,
      env=environment,
    )
    return json.loads(result.stdout)

  created = tool("create", details={"marker": "test-brand-tool", "title": "Orcas Church", "created_by": "Paul"})
  assert created["ok"] and created["brand"]["title"] == "Orcas Church"
  changed = tool("update", "--marker=test-brand-tool", details={"title": "Orcas Church Bible", "tagline": "Read it"})
  assert changed["brand"]["title"] == "Orcas Church Bible" and changed["brand"]["tagline"] == "Read it"
  (tmp_path / "tab.png").write_bytes(PNG)
  uploaded = tool("upload-icon", "--marker=test-brand-tool", "--kind=tab", f"--file={tmp_path / 'tab.png'}",
                  "--name=tab.png")
  assert uploaded["brand"]["icons"]["tab"]["data_uri"].startswith("data:image/png;base64,")
  assert tool("remove-icon", "--marker=test-brand-tool", "--kind=tab")["brand"]["icons"]["tab"] is None
  assert [brand["marker"] for brand in tool("list")["brands"] if brand["marker"] == "test-brand-tool"]
  assert tool("delete", "--marker=test-brand-tool")["ok"]
  assert tool("get", "--marker=test-brand-tool") == {
    "ok": False, "error": "That site address was not found. It may have been deleted.",
  }
