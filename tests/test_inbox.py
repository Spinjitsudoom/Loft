"""The inbox: batches of books dropped in a folder, worked out and filed by Loft."""
import zipfile

import pytest

from conftest import png
from loft import autofill, comicvine, inbox, libsettings, lookups, metron
from loft.comicmeta import Hints

HASH = "9232114fcf5d3f3465bc97ca214596f0"


@pytest.fixture
def box(cfg, tmp_path):
    folder = tmp_path / "inbox"
    folder.mkdir()
    libsettings.update_library(cfg, {"inbox_dir": str(folder)})
    return folder


@pytest.fixture
def online(monkeypatch):
    """lookups.search answers from `answers["found"]`; every query is kept in `asked`."""
    asked, answers = [], {"found": [], "failed": []}

    def search(c, **q):
        asked.append(q)
        if q.get("failed") is not None:
            q["failed"].extend(answers["failed"])
        return [dict(x) for x in answers["found"]]

    monkeypatch.setattr(lookups, "search", search)
    return asked, answers


@pytest.fixture
def comic_db(monkeypatch):
    monkeypatch.setattr(comicvine, "key", lambda cfg: "k")
    monkeypatch.setattr(metron, "key", lambda cfg: ("", ""))
    comicvine._limited_until = 0.0
    yield
    comicvine._limited_until = 0.0


def book(title, authors, source="Open Library", **more):
    return {"key": "", "source": source, "title": title, "authors": authors, "series": "", "series_index": None,
            "published": "2014", "publisher": "Ford Street", "language": "en", "isbn": "", "tags": ["Fiction"],
            "description": "A story.", "cover_url": None, **more}


def issue(series, number, year, **more):
    return {"key": "", "source": "Comic Vine", "title": f"{series} #{number}", "authors": ["Tom Tully"],
            "series": series, "series_index": float(number), "published": f"{year}-05", "publisher": "IPC",
            "language": "", "isbn": "", "tags": [], "description": "An issue.", "cover_url": None,
            "cover_year": year, "link": "https://comicvine.gamespot.com/valiant-477/4000-1/", **more}


def comic(path, members):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        for m in members:
            z.writestr(m, png((40, 40, 40)))
    return path


def ident(cfg, path, box):
    from loft.sniff import sniff
    return inbox.identify(cfg, path, sniff(path)[0], box)


# ---------- what each file is ----------

def test_ebook_files_on_its_own_details(cfg, box, make_epub, online):
    asked, _ = online
    p = make_epub(box / f"{HASH}.epub", title="Spirit Eyes", author="Lynn Hones")
    found = ident(cfg, p, box)
    assert found.state == "sure" and not found.comic
    assert (found.details["title"], found.details["authors"]) == ("Spirit Eyes", ["Lynn Hones"])
    assert asked == []


@pytest.mark.parametrize("title", [HASH, "Unknown", "Untitled", "calibre", "9232114fcf5d3f3465bc97ca214596f0x"])
def test_junk_titles_are_not_names(cfg, box, make_epub, online, title):
    name = "9232114fcf5d3f3465bc97ca214596f0x" if title.endswith("x") else HASH
    p = make_epub(box / f"{name}.epub", title=title, author="Lynn Hones")
    assert ident(cfg, p, box).state == "need"


def test_isbn_alone_is_not_sure(cfg, box, make_epub, online):
    _, answers = online
    answers["found"] = [book("The Ice-Cream Man", ["Jenny Mounfield"], isbn="9781925000719")]
    alone = make_epub(box / f"{HASH}.epub", title=HASH, author="", isbn="9781925000719")
    assert ident(cfg, alone, box).state == "need"
    with_author = make_epub(box / "b" / f"{HASH}.epub", title=HASH, author="Jenny Mounfield", isbn="9781925000719")
    found = ident(cfg, with_author, box)
    assert found.state == "sure" and found.details["title"] == "The Ice-Cream Man"
    assert found.details["description"] == "A story."


def test_book_found_by_its_folder_name(cfg, box, make_epub, online):
    asked, answers = online
    answers["found"] = [book("Spirit Eyes", ["Lynn Hones"])]
    p = make_epub(box / "Spirit Eyes - Lynn Hones" / f"{HASH}.epub", title=HASH, author="")
    found = ident(cfg, p, box)
    assert found.state == "sure" and found.details["authors"] == ["Lynn Hones"]
    assert any(q.get("title") == "Spirit Eyes" for q in asked)


def test_comic_files_from_its_inner_name(cfg, box, online):
    asked, _ = online
    p = comic(box / f"{HASH}.cbz", ["Valor 003 (EC - Aug 1955) (no ibc) (Ontology)/01.jpg",
                                    "Valor 003 (EC - Aug 1955) (no ibc) (Ontology)/02.jpg"])
    found = ident(cfg, p, box)
    assert found.state == "sure" and found.comic and asked == []
    d = found.details
    assert (d["title"], d["series"], d["series_index"], d["published"], d["publisher"]) == \
        ("Valor #3", "Valor", 3.0, "1955-08", "EC")


def test_comic_without_a_year_asks_the_database(cfg, box, online, comic_db):
    _, answers = online
    answers["found"] = [issue("Valiant", 477, 1966)]
    p = comic(box / f"{HASH}.cbz", ["Valiant 477/01.jpg", "Valiant 477/02.jpg"])
    found = ident(cfg, p, box)
    assert found.state == "sure" and found.details["series_index"] == 477.0
    assert found.details["details_source"] == "Comic Vine" and found.details["details_link"].startswith("https://comicvine")


def test_comic_without_a_year_or_database_needs_you(cfg, box, online):
    p = comic(box / f"{HASH}.cbz", ["UXM 250 (Large)/01.jpg", "UXM 250 (Large)/02.jpg"])
    found = ident(cfg, p, box)
    assert found.state == "need" and found.reason == "Inside: “UXM 250 (Large)”"
    assert (found.hints.series, found.hints.number) == ("UXM", "250")


def test_comic_with_page_numbers_only_needs_you(cfg, box, online, comic_db):
    p = comic(box / f"{HASH}.cbz", ["001.jpg", "002.jpg"])
    found = ident(cfg, p, box)
    assert found.state == "need" and found.reason == "Pages only say “001”"


def test_resting_database_means_lookup(cfg, box, online, comic_db):
    import time
    comicvine._limited_until = time.time() + 600
    p = comic(box / f"{HASH}.cbz", ["Valiant 477/01.jpg"])
    assert ident(cfg, p, box).state == "lookup"


def test_failing_database_means_lookup(cfg, box, online, comic_db):
    _, answers = online
    answers["failed"] = ["Comic Vine"]
    p = comic(box / f"{HASH}.cbz", ["Valiant 477/01.jpg"])
    assert ident(cfg, p, box).state == "lookup"


def test_lookups_off_uses_only_the_file(cfg, box, online, comic_db):
    asked, _ = online
    libsettings.update_library(cfg, {"online_lookups": False})
    p = comic(box / f"{HASH}.cbz", ["Valiant 477/01.jpg"])
    found = ident(cfg, p, box)
    assert found.state == "need" and asked == []


def test_names_in_order(box, tmp_path):
    p = box / "Tom Strong 16" / f"{HASH}.cbz"
    comic(p, ["001.jpg"])
    assert inbox.names(p, box, comic=True) == ["Tom Strong 16"]
    named = comic(box / "Valiant 477.cbz", ["Valiant 477 (1966)/01.jpg"])
    assert inbox.names(named, box, comic=True) == ["Valiant 477", "Valiant 477 (1966)"]
