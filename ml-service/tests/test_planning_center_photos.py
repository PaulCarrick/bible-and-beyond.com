"""A member's picture from Planning Center (planning_center_photos.py): the People photo becomes the head shot of a
connected account that has none, once. Planning Center and the picture's download are faked; the database is real,
with @pc-photos-test.example accounts."""

import io

import pytest
from PIL import Image

import head_shots
import pii_sql
import planning_center
import planning_center_photos
import site_users
from search import connect

DOMAIN = "pc-photos-test.example"
PHOTO = "https://avatars.planningcenteronline.com/uploads/person/123-456/avatar.jpg"


def photo() -> bytes:
  output = io.BytesIO()
  Image.new("RGB", (600, 400), (30, 90, 160)).save(output, "JPEG")
  return output.getvalue()


def test_only_real_photos_on_planning_center_are_fetched():
  assert planning_center_photos.is_photo(PHOTO)
  assert planning_center_photos.is_photo("https://planningcenteronline.com/a.png")
  # Planning Center's stand-ins for people without a photo.
  assert not planning_center_photos.is_photo("https://people.planningcenteronline.com/static/no_photo_thumbnail_man_gray.svg")
  assert not planning_center_photos.is_photo("https://avatars.planningcenteronline.com/no_photo_thumbnail_gray.png")
  # Other hosts, plain http and nothing at all.
  assert not planning_center_photos.is_photo("https://example.com/avatar.jpg")
  assert not planning_center_photos.is_photo("https://planningcenteronline.com.example.com/avatar.jpg")
  assert not planning_center_photos.is_photo("http://avatars.planningcenteronline.com/uploads/avatar.jpg")
  assert not planning_center_photos.is_photo("")
  assert not planning_center_photos.is_photo(None)


@pytest.fixture
def accounts(monkeypatch):
  downloads = []

  def download(address):
    downloads.append(address)
    return photo()

  monkeypatch.setattr(planning_center_photos, "_download", download)

  def clear():
    with connect() as connection:
      pii_sql.delete_users(connection, f"%@{DOMAIN}")

  clear()
  yield downloads
  clear()


def new_account(name):
  return site_users.create_user(f"{name}@{DOMAIN}", "correct horse battery", True, False, first_name=name.title())["id"]


def version(user_id):
  with connect() as connection:
    return connection.execute("SELECT head_shot_version FROM users WHERE id = %s", (user_id,)).fetchone()[0]


def test_the_photo_is_added_once_and_a_removed_picture_is_not_put_back(accounts):
  user_id = new_account("ann")
  assert planning_center_photos.add_if_none(user_id, PHOTO)
  assert version(user_id) == 1 and head_shots.path_for(user_id).exists()
  head_shots.remove(user_id)
  assert not planning_center_photos.add_if_none(user_id, PHOTO)
  assert version(user_id) is None
  assert accounts == [PHOTO]


def test_an_account_with_its_own_picture_or_no_photo_is_left_alone(accounts):
  own = new_account("ben")
  head_shots.save(own, photo())
  assert not planning_center_photos.add_if_none(own, PHOTO)
  assert version(own) == 1
  none = new_account("cal")
  assert not planning_center_photos.add_if_none(none, "https://people.planningcenteronline.com/static/no_photo_thumbnail_gray.png")
  assert version(none) is None
  assert accounts == []


def test_a_failed_download_is_tried_again_and_the_import_goes_on(accounts, monkeypatch):
  user_id = new_account("dee")

  def fails(address):
    raise OSError("unreachable")

  monkeypatch.setattr(planning_center_photos, "_download", fails)
  assert not planning_center_photos.add_if_none(user_id, PHOTO)
  monkeypatch.setattr(planning_center_photos, "_download", lambda address: photo())
  assert planning_center_photos.add_if_none(user_id, PHOTO)


def test_an_imported_account_gets_the_photo_of_its_person(accounts, monkeypatch):
  monkeypatch.setattr(planning_center, "get", lambda path, params=None: {"data": {"attributes": {"avatar": PHOTO}}})
  user_id = new_account("eve")
  assert planning_center_photos.add_for_person(user_id, "4242")
  assert version(user_id) == 1
