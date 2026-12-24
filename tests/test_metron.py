"""Metron as a lookup source for comics, with answers shaped like Metron's API."""

import base64
import io
import urllib.error
import urllib.parse

import pytest

from loft import libsettings, metron
from loft.comicmeta import Hints
from loft.openlibrary import LookupFailed

USER, PASSWORD = "reader", "s3cret-pass"
LISTED = {"id": 81, "series": {"name": "Four Color", "volume": 2, "year_began": 1942}, "number": "1203",
          "issue": "Four Color (1942) #1203", "cover_date": "1962-03-01",
          "image": "https://static.metron.cloud/media/issue/2020/01/01/fc1203.jpg"}
DETAIL = {**LISTED, "publisher": {"id": 3, "name": "Dell"}, "title": "", "name": ["The Wonderful Adventures of Pinocchio"],
          "desc": "Adapted from the 1940 film.", "resource_url": "https://metron.cloud/issue/four-color-1942-1203/",
          "credits": [{"creator": "Chase Craig", "role": [{"name": "Writer"}]},
                      {"creator": "Walt Kelly", "role": [{"name": "Penciller"}, {"name": "Inker"}]},
                      {"creator": "Someone Else", "role": [{"name": "Letterer"}]}]}


@pytest.fixture
def mt(cfg, monkeypatch):
    monkeypatch.setattr(libsettings, "metron_account", lambda cfg, stored=None: (USER, PASSWORD))
    monkeypatch.setattr(metron, "_pace", lambda: None)
    metron._cache.clear()
    metron._limited_until = 0.0
    asked = []

    def fake(url, auth):
        asked.append((url, auth))
        path = urllib.parse.urlsplit(url).path
        if path == "/api/issue/":
            return {"count": 1, "next": None, "results": [LISTED]}
        return DETAIL

    monkeypatch.setattr(metron, "_get", fake)
    return asked


def test_series_number_year_filters(cfg, mt):
    found = metron.search(cfg, title="The Wonderful Adventures of Pinocchio",
                          hints=Hints(series="Four Color", number="1203", year=1962))
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(mt[0][0]).query))
    assert (q["series_name"], q["number"], q["cover_year"]) == ("Four Color", "1203", "1962")
    top = found[0]
    assert (top["series"], top["series_index"], top["publisher"], top["published"]) == ("Four Color", 1203.0, "Dell", "1962-03")
    assert top["authors"] == ["Chase Craig", "Walt Kelly"]
    assert top["title"] == "The Wonderful Adventures of Pinocchio"
    assert top["source"] == "Metron" and top["link"].startswith("https://metron.cloud/issue/")
    assert top["cover_url"].startswith("https://static.metron.cloud/media/")


def test_title_only_tries_title_as_series(cfg, mt):
    metron.search(cfg, title="Avatar", hints=Hints())
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(mt[0][0]).query))
    assert q["series_name"] == "Avatar" and "number" not in q


def test_basic_auth_header_and_no_password_in_errors(cfg, monkeypatch):
    monkeypatch.setattr(libsettings, "metron_account", lambda cfg, stored=None: (USER, PASSWORD))
    monkeypatch.setattr(metron, "_pace", lambda: None)
    metron._cache.clear()
    metron._limited_until = 0.0
    seen = {}

    def refuse(request, timeout):
        seen["auth"] = request.get_header("Authorization")
        raise urllib.error.HTTPError(request.full_url, 401, "no", {}, io.BytesIO(b""))

    monkeypatch.setattr(metron.urllib.request, "urlopen", refuse)
    with pytest.raises(metron.KeyRefused) as e:
        metron.search(cfg, title="Avatar", hints=Hints())
    assert seen["auth"] == "Basic " + base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()
    assert PASSWORD not in str(e.value)


def test_429_sets_limited_for_retry_after(cfg, monkeypatch):
    monkeypatch.setattr(libsettings, "metron_account", lambda cfg, stored=None: (USER, PASSWORD))
    monkeypatch.setattr(metron, "_pace", lambda: None)
    metron._cache.clear()
    metron._limited_until = 0.0

    def busy(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 429, "slow down", {"Retry-After": "120"}, io.BytesIO(b""))

    monkeypatch.setattr(metron.urllib.request, "urlopen", busy)
    with pytest.raises(metron.Limited):
        metron.search(cfg, title="Avatar", hints=Hints())
    assert metron.limited()


def test_not_asked_without_account(cfg, monkeypatch):
    monkeypatch.setattr(libsettings, "metron_account", lambda cfg, stored=None: ("", ""))
    with pytest.raises(LookupFailed):
        metron.search(cfg, title="Avatar", hints=Hints())


def test_check_account_refused(monkeypatch):
    monkeypatch.setattr(metron, "_pace", lambda: None)
    metron._limited_until = 0.0

    def refuse(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 401, "no", {}, io.BytesIO(b""))

    monkeypatch.setattr(metron.urllib.request, "urlopen", refuse)
    with pytest.raises(ValueError) as e:
        metron.check_account(USER, PASSWORD)
    assert PASSWORD not in str(e.value)
