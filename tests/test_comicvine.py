"""Comic Vine as a lookup source for comics, with answers shaped like Comic Vine's API."""

import urllib.parse

import pytest

from loft import comicvine, libsettings, openlibrary
from loft.comicmeta import Hints
from loft.openlibrary import LookupFailed, LookupsOff

KEY = "0123456789abcdef0123456789abcdef01234567"


def issue(id, name, number, date, volume_id, volume, **more):
    return {"id": id, "name": name, "issue_number": str(number), "cover_date": date,
            "volume": {"id": volume_id, "name": volume},
            "image": {"original_url": f"https://comicvine.gamespot.com/a/uploads/original/1/{id}.jpg",
                      "medium_url": f"https://comicvine.gamespot.com/a/uploads/scale_medium/1/{id}.jpg"},
            "site_detail_url": f"https://comicvine.gamespot.com/issue/4000-{id}/", **more}


PINOCCHIO = issue(1203, "Walt Disney's The Wonderful Adventures of Pinocchio", 1203, "1962-03-01", 1942, "Four Color")
OLD_PINOCCHIO = issue(92, "Walt Disney's Pinocchio", 92, "1945-12-01", 1942, "Four Color")
DETAILS = {
    1203: {**PINOCCHIO, "description": "<p>Adapted from the 1940 film.</p>", "person_credits": [
        {"name": "Chase Craig", "role": "writer"}, {"name": "Walt Kelly", "role": "penciler, inker"},
        {"name": "Someone Else", "role": "letterer"}, {"name": "Norm McGary", "role": "cover"}]},
    92: {**OLD_PINOCCHIO, "description": "", "person_credits": [{"name": "Walt Kelly", "role": "artist"}]},
}
VOLUMES = {1942: {"id": 1942, "name": "Four Color", "start_year": "1942", "publisher": {"name": "Dell"}},
           77: {"id": 77, "name": "Avatar: The Last Airbender", "start_year": "2012", "publisher": {"name": "Dark Horse"}}}
AVATAR_4 = issue(5004, "The Search Part 1", 4, "2013-03-01", 77, "Avatar: The Last Airbender")


@pytest.fixture
def cv(cfg, monkeypatch):
    monkeypatch.setattr(libsettings, "comicvine_key", lambda cfg, stored=None: KEY)
    monkeypatch.setattr(comicvine, "GAP", 0)
    comicvine._cache.clear()
    comicvine._used.clear()
    comicvine._limited_until = 0.0
    asked = []
    answers = {"search": [OLD_PINOCCHIO, PINOCCHIO], "error": None}

    def fake(url):
        parts = urllib.parse.urlsplit(url)
        q = dict(urllib.parse.parse_qsl(parts.query))
        asked.append((parts.path, q))
        if answers["error"]:
            return {"status_code": answers["error"], "error": "nope", "results": []}
        path = parts.path.removeprefix("/api")
        if path == "/search/":
            return {"status_code": 1, "results": answers["search"]}
        if path.startswith("/issue/4000-"):
            return {"status_code": 1, "results": DETAILS.get(int(path.split("-")[1].strip("/")),
                                                             {**AVATAR_4, "person_credits": []})}
        if path.startswith("/volume/4050-"):
            return {"status_code": 1, "results": VOLUMES[int(path.split("-")[1].strip("/"))]}
        if path == "/volumes/":
            return {"status_code": 1, "results": answers["volumes"] if "volumes" in answers else [VOLUMES[77]]}
        if path == "/issues/":
            return {"status_code": 1, "results": answers.get("issues", [AVATAR_4])}
        raise AssertionError(path)

    monkeypatch.setattr(comicvine, "_get", fake)
    return asked, answers


def test_title_search_finds_four_color_1203(cfg, cv):
    found = comicvine.search(cfg, title="The Wonderful Adventures of Pinocchio",
                             hints=Hints(year=1962, month=3, publisher="Dell"))
    top = found[0]
    assert (top["series"], top["series_index"], top["publisher"], top["published"]) == ("Four Color", 1203.0, "Dell", "1962-03")
    assert top["authors"] == ["Chase Craig", "Walt Kelly"]
    assert top["source"] == "Comic Vine" and top["link"].startswith("https://comicvine.gamespot.com/")
    assert "comicvine.gamespot.com/a/uploads/" in top["cover_url"]
    assert top["description"] == "Adapted from the 1940 film."
    assert top["cover_year"] == 1962


def test_series_and_number_go_through_the_volume(cfg, cv):
    asked, _ = cv
    found = comicvine.search(cfg, title="Avatar", hints=Hints(series="Avatar: The Last Airbender", number="4"))
    assert found[0]["title"] == "The Search Part 1" and found[0]["series_index"] == 4.0
    issues = [q for p, q in asked if p.endswith("/issues/")]
    assert issues and issues[0]["filter"] == "volume:77,issue_number:4"


def test_a_number_beyond_newer_runs_finds_the_long_old_one(cfg, cv):
    """"Uncanny X-Men 254" has no year: the three newest runs stop near #20-#35, so #254 is the 1963 run."""
    asked, answers = cv
    answers["volumes"] = [
        {"id": 2018, "name": "Uncanny X-Men", "start_year": "2018", "count_of_issues": 22},
        {"id": 2016, "name": "Uncanny X-Men", "start_year": "2016", "count_of_issues": 19},
        {"id": 2013, "name": "Uncanny X-Men", "start_year": "2013", "count_of_issues": 35},
        {"id": 1963, "name": "Uncanny X-Men", "start_year": "1963", "count_of_issues": 544},
        {"id": 1, "name": "Uncanny X-Men: First Class", "start_year": "2009", "count_of_issues": 300},
    ]
    comicvine.search(cfg, title="Uncanny X-Men #254", hints=Hints(series="Uncanny X-Men", number="254"))
    issues = [q["filter"] for p, q in asked if p.endswith("/issues/")]
    assert issues[0] == "volume:1963,issue_number:254"
    assert "volume:2018,issue_number:254" not in issues
    assert [p for p, q in asked if p.endswith("/volumes/")] and "count_of_issues" in next(
        q["field_list"] for p, q in asked if p.endswith("/volumes/"))


def test_with_no_issue_counts_the_newest_runs_still_come_first(cfg, cv):
    asked, answers = cv
    answers["volumes"] = [{"id": n, "name": "Avatar", "start_year": str(n)} for n in (2010, 2012, 2014, 2016)]
    comicvine.search(cfg, title="Avatar #4", hints=Hints(series="Avatar", number="4"))
    issues = [q["filter"] for p, q in asked if p.endswith("/issues/")]
    assert issues[:3] == ["volume:2016,issue_number:4", "volume:2014,issue_number:4", "volume:2012,issue_number:4"]


def test_only_top_five_get_details(cfg, cv):
    asked, answers = cv
    answers["search"] = [issue(i, f"Pinocchio {i}", i, "1962-03-01", 1942, "Four Color") for i in range(1, 10)]
    comicvine.search(cfg, title="Pinocchio", hints=Hints())
    assert len([p for p, _ in asked if "/issue/4000-" in p]) <= 5


def test_answers_are_cached(cfg, cv):
    asked, _ = cv
    comicvine.search(cfg, title="The Wonderful Adventures of Pinocchio", hints=Hints())
    n = len(asked)
    comicvine.search(cfg, title="The Wonderful Adventures of Pinocchio", hints=Hints())
    assert len(asked) == n


def test_the_key_is_never_part_of_the_cache(cfg, cv):
    comicvine.search(cfg, title="Pinocchio", hints=Hints())
    assert not any(KEY in str(k) for k in comicvine._cache)


def test_bad_key_message_has_no_key(cfg, cv):
    _, answers = cv
    answers["error"] = 100
    with pytest.raises(comicvine.KeyRefused) as e:
        comicvine.search(cfg, title="Pinocchio", hints=Hints())
    assert KEY not in str(e.value)


def test_limited(cfg, cv):
    asked, answers = cv
    answers["error"] = 107
    with pytest.raises(comicvine.Limited):
        comicvine.search(cfg, title="Pinocchio", hints=Hints())
    assert comicvine.limited()
    n = len(asked)
    with pytest.raises(comicvine.Limited):
        comicvine.search(cfg, title="Another", hints=Hints())
    assert len(asked) == n


def test_html_answer_is_a_failure(cfg, cv, monkeypatch):
    def html(url):
        raise ValueError("not JSON")
    monkeypatch.setattr(comicvine, "_get", html)
    with pytest.raises(LookupFailed) as e:
        comicvine.search(cfg, title="Pinocchio", hints=Hints())
    assert KEY not in str(e.value)


def test_lookups_off(cfg, cv, monkeypatch):
    monkeypatch.setattr(openlibrary, "get_library", lambda cfg: {"online_lookups": False})
    with pytest.raises(LookupsOff):
        comicvine.search(cfg, title="Pinocchio", hints=Hints())


def test_cover_host_allowed(cfg, monkeypatch):
    monkeypatch.setattr(openlibrary, "_get", lambda url, limit: b"image")
    assert openlibrary.fetch_cover(cfg, "https://comicvine.gamespot.com/a/uploads/original/1/1.jpg") == b"image"
    with pytest.raises(ValueError):
        openlibrary.fetch_cover(cfg, "https://comicvine.gamespot.com/other/1.jpg")


def test_checking_a_key_really_asks(cfg, cv):
    asked, _ = cv
    comicvine.check_key(KEY)
    comicvine.check_key(KEY)
    assert len([p for p, _ in asked if p.endswith("/search/")]) == 2


def test_stays_inside_the_hourly_limit(cfg, cv, monkeypatch):
    asked, _ = cv
    monkeypatch.setattr(comicvine, "PER_HOUR", 2)
    comicvine._ask(KEY, "/search/", query="a")
    comicvine._ask(KEY, "/search/", query="b")
    n = len(asked)
    with pytest.raises(comicvine.Limited):
        comicvine._ask(KEY, "/search/", query="c")
    assert len(asked) == n and comicvine.limited()


def test_it_says_which_runs_it_asked_about(cfg, cv):
    """Look up details shows where Comic Vine looked, so a miss can be explained."""
    _, answers = cv
    answers["volumes"] = [
        {"id": 2006, "name": "Uncanny X-Men Annual", "start_year": "2006", "count_of_issues": 1},
        {"id": 2014, "name": "Uncanny X-Men Annual", "start_year": "2014", "count_of_issues": 2},
    ]
    answers["issues"] = []      # neither run has a #15
    notes: list = []
    comicvine.search(cfg, title="Uncanny X-Men Annual #15", hints=Hints(series="Uncanny X-Men Annual", number="15"),
                     asked=notes)
    assert notes == ["Uncanny X-Men Annual (2014, 2 issues)", "Uncanny X-Men Annual (2006, 1 issue)",
                     "a search for “Uncanny X-Men Annual #15”"]


def test_it_says_when_no_run_has_the_name(cfg, cv):
    _, answers = cv
    answers["volumes"] = []
    notes: list = []
    comicvine.search(cfg, title="UXM #321", hints=Hints(series="UXM", number="321"), asked=notes)
    assert notes[0] == "no run named “UXM”"
