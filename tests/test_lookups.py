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
