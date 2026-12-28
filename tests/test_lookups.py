"""Looking a book up in every source at once (src/loft/lookups.py): ISBN and title together."""
import pytest

from loft import googlebooks, hardcover, lookups, openlibrary

FABUMOUSE = {"title": "A Fabumouse School Adventure", "authors": ["Geronimo Stilton"], "publisher": "Scholastic",
             "published": "2011", "language": "en", "isbn": "", "tags": [], "description": "", "cover_url": None}
COLOURING = {**FABUMOUSE, "title": "Boating in the Sea! Kids Coloring Book", "authors": ["Bold Illustrations"]}


@pytest.fixture
def sources(monkeypatch, cfg):
    """Google Books and Open Library faked: by ISBN they know `by_isbn`, by title `by_title`."""
    asked = []
    known = {"by_isbn": [], "by_title": []}

    def fake(name):
        def search(cfg, *, title="", author="", isbn=""):
            asked.append((name, "isbn" if len(openlibrary.normal_isbn(isbn)) in (10, 13) else "title"))
            pool = known["by_isbn"] if asked[-1][1] == "isbn" else known["by_title"]
            return [dict(c) for c in pool]
        return search

    monkeypatch.setattr(googlebooks, "key", lambda cfg: "a-key")
    monkeypatch.setattr(googlebooks, "search", lambda cfg, **q: [{**c, "source": "Google Books"} for c in fake("Google Books")(cfg, **q)])
    monkeypatch.setattr(openlibrary, "search", fake("Open Library"))
    monkeypatch.setattr(hardcover, "key", lambda cfg: "")
    return asked, known


def test_a_wrong_isbn_in_the_file_doesnt_hide_the_book(cfg, sources):
    # A Kindle file whose ISBN belongs to another book: by ISBN only, the lookup found a colouring book.
    asked, known = sources
    known["by_isbn"], known["by_title"] = [COLOURING], [FABUMOUSE]
    found = lookups.search(cfg, title="A Fabumouse School Adventure", author="Geronimo Stilton", isbn="9781234567897")
    assert [c["title"] for c in found] == ["A Fabumouse School Adventure", "A Fabumouse School Adventure"]
    assert {kind for _, kind in asked} == {"isbn", "title"}


def test_isbn_matches_that_agree_come_first_and_arent_repeated(cfg, sources):
    _, known = sources
    exact = {**FABUMOUSE, "isbn": "9780545331449", "description": "From the ISBN."}
    other = {**FABUMOUSE, "title": "A Fabumouse School Adventure (Geronimo Stilton #38)", "isbn": "9780545331456"}
    known["by_isbn"], known["by_title"] = [exact], [exact, other]
    found = lookups.search(cfg, title="A Fabumouse School Adventure", author="Geronimo Stilton", isbn="9780545331449")
    google = [c for c in found if c["source"] == "Google Books"]
    assert [c["isbn"] for c in google] == ["9780545331449", "9780545331456"]


def test_an_isbn_alone_is_still_searched_by_isbn(cfg, sources):
    asked, known = sources
    known["by_isbn"] = [COLOURING]
    found = lookups.search(cfg, isbn="9781234567897")
    assert {kind for _, kind in asked} == {"isbn"} and found[0]["title"] == COLOURING["title"]


def test_titles_that_resemble_each_other():
    same = lookups.resembles
    assert same("A Fabumouse School Adventure", "A Fabumouse School Adventure (Geronimo Stilton #38)")
    assert same("Assassin's Creed: Revelations", "Revelations")
    assert not same("A Fabumouse School Adventure", "Boating in the Sea! Kids Coloring Book")
    assert same("", "Anything")          # nothing to compare with: kept


# ---------- comics: Comic Vine and Metron first, steered by the file ----------

from loft import anilist, comicvine, metron  # noqa: E402
from loft.comicmeta import Hints  # noqa: E402

ISSUE = {"title": "Walt Disney's The Wonderful Adventures of Pinocchio", "authors": ["Chase Craig"], "series": "Four Color",
         "series_index": 1203.0, "published": "1962-03", "publisher": "Dell", "language": "", "isbn": "", "tags": [],
         "description": "", "cover_url": None, "cover_year": 1962}


@pytest.fixture
def comic_sources(monkeypatch, sources):
    seen = {}

    def comic(name, extra):
        def search(cfg, *, title="", hints=None, asked=None):
            seen[name] = hints
            return [{**ISSUE, **extra, "source": name}]
        return search

    monkeypatch.setattr(comicvine, "key", lambda cfg: "k")
    monkeypatch.setattr(metron, "key", lambda cfg: ("u", "p"))
    monkeypatch.setattr(comicvine, "search", comic("Comic Vine", {"link": "https://comicvine.gamespot.com/x/4000-1/"}))
    monkeypatch.setattr(metron, "search", comic("Metron", {"description": "From Metron.", "link": "https://metron.cloud/issue/x/"}))
    monkeypatch.setattr(anilist, "search", lambda cfg, **q: [{**FABUMOUSE, "title": "Pinocchio", "source": "AniList"}])
    sources[1]["by_title"] = [FABUMOUSE]
    return seen


def test_comic_sources_come_first(cfg, comic_sources, monkeypatch):
    monkeypatch.setattr(lookups, "merge_issues", lambda found: found)  # see each source's own match
    found = lookups.search(cfg, title="Pinocchio", comic=True)
    assert [c["source"] for c in found] == ["Comic Vine", "Metron", "Google Books", "Open Library", "AniList"]


def test_not_comic_never_asks_comic_sources(cfg, comic_sources):
    found = lookups.search(cfg, title="Pinocchio")
    assert not comic_sources and all(c["source"] not in ("Comic Vine", "Metron") for c in found)


def test_same_issue_from_both_is_one(cfg, comic_sources):
    found = lookups.search(cfg, title="Pinocchio", comic=True)
    issues = [c for c in found if c.get("series") == "Four Color"]
    assert len(issues) == 1
    assert issues[0]["source"] == "Comic Vine" and issues[0]["link"].startswith("https://comicvine")
    assert issues[0]["description"] == "From Metron."


def test_hints_reach_the_comic_sources(cfg, comic_sources):
    lookups.search(cfg, title="Pinocchio", comic=True, hints=Hints(series="Four Color", year=1962))
    assert comic_sources["Comic Vine"].year == 1962 and comic_sources["Metron"].series == "Four Color"


def test_lookup_route_reads_the_books_file(cfg, client, comic_sources):
    import zipfile
    from loft.db import session
    path = cfg.books_dirs[0] / "Walt Disney" / "The Wonderful Adventures of Pinocchio -- Four Color, Volume 2, 1962 mar -- Dell.cbz"
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("page1.png", b"x")
    with session(cfg.db_path) as con:
        bid = con.execute("INSERT INTO books(title, sort_title, authors, published, added_at, updated_at) "
                          "VALUES ('The Wonderful Adventures of Pinocchio', 'w', '[]', '1939', 1, 1)").lastrowid
        con.execute("INSERT INTO book_files(book_id, path, format, size, mtime, root) VALUES (?, ?, 'cbz', 1, 1, ?)",
                    (bid, str(path), str(cfg.books_dirs[0])))
    r = client.get(f"/api/lookup?title=The+Wonderful+Adventures+of+Pinocchio&comic=true&book={bid}&year=1939")
    assert r.status_code == 200
    assert comic_sources["Comic Vine"].year == 1962 and comic_sources["Comic Vine"].publisher == "Dell"


def test_search_reports_which_sources_failed(cfg, comic_sources, monkeypatch):
    def broken(*a, **k):
        raise comicvine.KeyRefused("refused")
    monkeypatch.setattr(comicvine, "search", broken)
    failed = []
    found = lookups.search(cfg, title="Pinocchio", comic=True, failed=failed)
    assert found and failed == ["Comic Vine"]


def test_lookup_route_takes_the_forms_series_and_number(cfg, client, comic_sources):
    from loft.db import session
    with session(cfg.db_path) as con:
        bid = con.execute("INSERT INTO books(title, sort_title, authors, series, added_at, updated_at) "
                          "VALUES ('Batman', 'b', '[]', 'Old Series', 1, 1)").lastrowid
        con.execute("INSERT INTO book_files(book_id, path, format, size, mtime, root) VALUES (?, '/none/Batman.cbz', 'cbz', 1, 1, ?)",
                    (bid, str(cfg.books_dirs[0])))
    r = client.get(f"/api/lookup?title=Batman&comic=true&book={bid}&series=Batman&number=423")
    assert r.status_code == 200
    assert comic_sources["Comic Vine"].series == "Batman" and comic_sources["Comic Vine"].number == "423"


# ---------- covers and silent sources in Look up details ----------

def _comic_book_with_cover(cfg, cover: bytes):
    import zipfile
    from loft.db import session
    path = cfg.books_dirs[0] / "Batman 423.cbz"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("001.jpg", cover)
    with session(cfg.db_path) as con:
        bid = con.execute("INSERT INTO books(title, sort_title, authors, added_at, updated_at) "
                          "VALUES ('Batman', 'b', '[]', 1, 1)").lastrowid
        con.execute("INSERT INTO book_files(book_id, path, format, size, mtime, root) VALUES (?, ?, 'cbz', 1, 1, ?)",
                    (bid, str(path), str(cfg.books_dirs[0])))
    return bid


def _cv_issues(monkeypatch, urls):
    monkeypatch.setattr(anilist, "search", lambda cfg, **q: [])
    monkeypatch.setattr(comicvine, "key", lambda cfg: "k")
    monkeypatch.setattr(metron, "key", lambda cfg: ("", ""))
    monkeypatch.setattr(comicvine, "search", lambda cfg, *, title="", hints=None, asked=None: [
        {**ISSUE, "source": "Comic Vine", "title": f"Batman #{i}", "series": "Batman", "series_index": float(i),
         "cover_year": 1988, "thumb_url": u} for i, u in enumerate(urls, 1)])


def test_lookup_lists_cover_matches_first(cfg, client, sources, monkeypatch):
    from test_covermatch import _art, _jpeg
    from loft import covermatch
    urls = ["https://comicvine.gamespot.com/a/1.jpg", "https://comicvine.gamespot.com/a/2.jpg"]
    _cv_issues(monkeypatch, urls)
    monkeypatch.setattr(covermatch, "_fetch", lambda u: _jpeg(_art(1 if u == urls[1] else 2)))
    bid = _comic_book_with_cover(cfg, _jpeg(_art(1), quality=95))
    r = client.get(f"/api/lookup?title=Batman&comic=true&book={bid}").json()
    assert r["matches"][0]["title"] == "Batman #2" and r["matches"][0]["cover_match"] is True
    assert not r["matches"][1].get("cover_match")


def test_lookup_says_which_comic_source_didnt_answer(cfg, client, sources, monkeypatch):
    monkeypatch.setattr(comicvine, "key", lambda cfg: "k")
    monkeypatch.setattr(metron, "key", lambda cfg: ("", ""))

    def busy(cfg, **q):
        raise openlibrary.LookupFailed("Comic Vine is busy")
    monkeypatch.setattr(comicvine, "search", busy)
    monkeypatch.setattr(anilist, "search", lambda cfg, **q: [])
    sources[1]["by_title"] = [FABUMOUSE]
    r = client.get("/api/lookup?title=Pinocchio&comic=true").json()
    assert r["matches"] and r["unanswered"] == [{"source": "Comic Vine", "reason": "Comic Vine is busy"}]


def test_lookup_does_not_wait_long_for_pictures(cfg, client, sources, monkeypatch):
    import time as t
    from test_covermatch import _art, _jpeg
    from loft import covermatch
    urls = [f"https://comicvine.gamespot.com/a/{i}.jpg" for i in range(6)]
    _cv_issues(monkeypatch, urls)

    def slow(u):
        t.sleep(1.5)
        return _jpeg(_art(2))
    monkeypatch.setattr(covermatch, "_fetch", slow)
    bid = _comic_book_with_cover(cfg, _jpeg(_art(1), quality=95))
    started = t.monotonic()
    r = client.get(f"/api/lookup?title=Batman&comic=true&book={bid}").json()
    assert t.monotonic() - started < 5 and len(r["matches"]) >= 6


def test_lookup_answers_in_time_when_a_picture_stalls(cfg, client, sources, monkeypatch):
    import time as t
    from test_covermatch import _art, _jpeg
    from loft import covermatch
    urls = [f"https://comicvine.gamespot.com/a/{i}.jpg" for i in range(6)]
    _cv_issues(monkeypatch, urls)

    def stalls(u):
        t.sleep(8)
        return _jpeg(_art(2))
    monkeypatch.setattr(covermatch, "_fetch", stalls)
    bid = _comic_book_with_cover(cfg, _jpeg(_art(1), quality=95))
    started = t.monotonic()
    r = client.get(f"/api/lookup?title=Batman&comic=true&book={bid}").json()
    assert t.monotonic() - started < 4.5 and len(r["matches"]) >= 6
    assert not any(m.get("cover_match") for m in r["matches"])


def test_lookup_inbox_param_ignored_for_members(cfg, client, sources, monkeypatch):
    from fastapi.testclient import TestClient
    from loft import covermatch
    client.post("/api/users", json={"username": "sam", "password": "samsamsam"})
    member = TestClient(client.app)
    member.post("/api/login", json={"username": "sam", "password": "samsamsam"})
    monkeypatch.setattr(covermatch, "file_cover", lambda p: pytest.fail("members can't compare inbox files"))
    _cv_issues(monkeypatch, ["https://comicvine.gamespot.com/a/1.jpg"])
    assert member.get("/api/lookup?title=Batman&comic=true&inbox=1").status_code == 200


def test_lookup_says_where_comic_vine_looked(cfg, client, sources, monkeypatch):
    monkeypatch.setattr(comicvine, "key", lambda cfg: "k")
    monkeypatch.setattr(metron, "key", lambda cfg: ("", ""))

    def looked(cfg, *, title="", hints=None, asked=None):
        asked.append("Uncanny X-Men Annual (2006, 1 issue)")
        return []
    monkeypatch.setattr(comicvine, "search", looked)
    monkeypatch.setattr(anilist, "search", lambda cfg, **q: [])
    r = client.get("/api/lookup?title=Uncanny+X-Men+Annual&comic=true&series=Uncanny+X-Men+Annual&number=15").json()
    assert r["asked"] == [{"source": "Comic Vine", "where": ["Uncanny X-Men Annual (2006, 1 issue)"]}]
