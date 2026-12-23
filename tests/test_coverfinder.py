"""Missing covers found on Open Library: by the ISBN in the book's file, else a title match Loft is sure of."""

import threading
import time

import pytest

from loft import coverfinder, editing, libsettings, openlibrary
from loft.covers import store_cover
from loft.db import session
from conftest import jpg

ISBN = "9780545393539"
ISBN_URL = f"https://covers.openlibrary.org/b/isbn/{ISBN}-L.jpg?default=false"
ID_URL = "https://covers.openlibrary.org/b/id/5-L.jpg?default=false"


class NotFound(Exception):
    code = 404


@pytest.fixture
def web(monkeypatch):
    """Open Library as the test says: `covers` maps a URL to bytes (or an exception); `found` is the search."""
    covers, found, asked = {}, {"matches": []}, []

    def get(url, limit):
        asked.append(url)
        value = covers.get(url, NotFound())
        if isinstance(value, Exception):
            raise value
        return value(url) if callable(value) else value

    def search(cfg, *, title="", author="", isbn=""):
        asked.append(("search", title, author))
        value = found["matches"]
        if isinstance(value, Exception):
            raise value
        return [dict(m) for m in value]

    monkeypatch.setattr(openlibrary, "_get", get)
    monkeypatch.setattr(openlibrary, "search", search)
    return covers, found, asked


@pytest.fixture
def book(cfg, add, tmp_path, make_epub):
    """A book with no cover; its file is an EPUB (with `isbn` inside, if given) or a path that isn't there."""
    def make(title="A Fabumouse School Adventure", authors=("Geronimo Stilton",), isbn=None, missing=False):
        bid = add(title, authors=authors)
        path = tmp_path / f"{bid}.epub"
        if not missing:
            make_epub(path, title=title, author=authors[0], isbn=isbn)
        with session(cfg.db_path) as con:
            con.execute("UPDATE book_files SET path = ?, format = 'epub' WHERE book_id = ?", (str(path), bid))
        return bid
    return make


def row(cfg, bid):
    with session(cfg.db_path) as con:
        return dict(con.execute("SELECT * FROM books WHERE id = ?", (bid,)).fetchone())


def tried(cfg, bid):
    with session(cfg.db_path) as con:
        r = con.execute("SELECT * FROM cover_search WHERE book_id = ?", (bid,)).fetchone()
        return dict(r) if r else None


def match(title="A Fabumouse School Adventure", authors=("Geronimo Stilton",), cover_url=ID_URL):
    return {"title": title, "authors": list(authors), "cover_url": cover_url, "source": "openlibrary"}


def test_book_without_cover_gets_one_by_isbn(cfg, book, web):
    covers, _, _ = web
    covers[ISBN_URL] = jpg((200, 30, 30), (60, 90))
    bid = book(isbn=ISBN)
    assert coverfinder.run(cfg, pause=0) == 1
    assert row(cfg, bid)["has_cover"] == 1
    assert tried(cfg, bid)["found"] == 1


def test_no_isbn_uses_a_sure_title_match(cfg, book, web):
    covers, found, _ = web
    covers[ID_URL] = jpg((30, 30, 200), (60, 90))
    found["matches"] = [match()]
    bid = book()
    assert coverfinder.run(cfg, pause=0) == 1
    assert row(cfg, bid)["has_cover"] == 1


def test_isbn_without_a_cover_falls_back_to_the_title(cfg, book, web):
    covers, found, _ = web
    covers[ID_URL] = jpg((30, 30, 200), (60, 90))     # the ISBN URL answers 404
    found["matches"] = [match()]
    bid = book(isbn=ISBN)
    assert coverfinder.run(cfg, pause=0) == 1
    assert row(cfg, bid)["has_cover"] == 1


def test_unsure_match_is_not_used(cfg, book, web):
    covers, found, _ = web
    covers[ID_URL] = jpg((30, 30, 200), (60, 90))
    found["matches"] = [match(title="Boating in the Sea! Kids Coloring Book", authors=["Someone Else"])]
    bid = book()
    assert coverfinder.run(cfg, pause=0) == 0
    assert row(cfg, bid)["has_cover"] == 0
    assert tried(cfg, bid)["found"] == 0


def test_books_with_a_cover_or_a_cover_lock_or_audio_are_left_alone(cfg, book, web):
    covered, locked, audio = book("Has one"), book("Locked"), book("Listened")
    editing.set_cover(cfg, covered, jpg((1, 2, 3), (60, 90)))
    with session(cfg.db_path) as con:
        con.execute("UPDATE books SET has_cover = 0, locked = '[\"cover\"]' WHERE id = ?", (locked,))
        con.execute("UPDATE books SET source = 'librivox', source_id = 'x' WHERE id = ?", (audio,))
    assert coverfinder.wanting(cfg) == []


def test_not_found_is_tried_again_after_30_days(cfg, book, web):
    bid = book()
    t = time.time()
    coverfinder.run(cfg, pause=0)
    assert bid not in coverfinder.wanting(cfg, now=t + 29 * 86400)
    assert bid in coverfinder.wanting(cfg, now=t + 31 * 86400)


def test_lookups_off_does_nothing(cfg, book, web):
    _, _, asked = web
    bid = book(isbn=ISBN)
    libsettings.update_library(cfg, {"online_lookups": False})
    assert coverfinder.run(cfg, pause=0) == 0
    assert tried(cfg, bid) is None and asked == []


def test_open_library_down_stops_without_deciding(cfg, book, web):
    covers, found, _ = web
    covers[ISBN_URL] = OSError("down")
    found["matches"] = openlibrary.LookupFailed("down")
    first, second = book(isbn=ISBN), book("Another", isbn=ISBN)
    assert coverfinder.run(cfg, pause=0) == 0
    assert tried(cfg, first)["tried_at"] == 0 and tried(cfg, second) is None    # not set aside: asked again
    assert coverfinder.wanting(cfg) == [second, first]


def test_unreadable_file_falls_back_to_the_title(cfg, book, web):
    covers, found, asked = web
    covers[ID_URL] = jpg((30, 30, 200), (60, 90))
    found["matches"] = [match()]
    bid = book(missing=True)
    assert coverfinder.isbn_of(cfg, bid) == ""
    assert coverfinder.run(cfg, pause=0) == 1
    assert any(a[0] == "search" for a in asked if isinstance(a, tuple))


def test_a_cover_set_meanwhile_wins(cfg, book, web):
    covers, _, _ = web
    bid = book(isbn=ISBN)

    def admin_sets_one_first(url):
        editing.set_cover(cfg, bid, jpg((10, 200, 10), (60, 90)))
        return jpg((200, 30, 30), (60, 90))

    covers[ISBN_URL] = admin_sets_one_first
    green = store_cover(cfg, 9999, jpg((10, 200, 10), (60, 90)))
    assert coverfinder.run(cfg, pause=0) == 0
    assert row(cfg, bid)["cover_color"] == green     # the admin's green, not Open Library's red


def test_not_a_picture_is_not_found(cfg, book, web):
    covers, _, _ = web
    covers[ISBN_URL] = b"<html>no</html>"
    bid = book(isbn=ISBN)
    assert coverfinder.run(cfg, pause=0) == 0
    assert row(cfg, bid)["has_cover"] == 0
    assert tried(cfg, bid)["found"] == 0


def test_a_pass_that_finds_covers_logs_once(cfg, book, web):
    covers, _, _ = web
    covers[ISBN_URL] = jpg((200, 30, 30), (60, 90))
    book(isbn=ISBN), book("Another", isbn=ISBN)
    assert coverfinder.run(cfg, pause=0) == 2
    with session(cfg.db_path) as con:
        logged = [dict(r) for r in con.execute("SELECT kind, text FROM activity WHERE kind = 'loft.covers'")]
    assert logged == [{"kind": "loft.covers", "text": "found covers for 2 books"}]


def test_waiting_for_autofill_is_skipped(cfg, book, web):
    bid = book()
    with session(cfg.db_path) as con:
        con.execute("INSERT INTO autofill(book_id, state) VALUES (?, 'waiting')", (bid,))
    assert bid not in coverfinder.wanting(cfg)


def test_finder_waits_for_autofill_then_runs(cfg, monkeypatch):
    ran, busy = threading.Event(), {"now": True}
    monkeypatch.setattr(coverfinder, "run", lambda c: ran.set())
    finder = coverfinder.CoverFinder(cfg, busy=lambda: busy["now"])
    finder.trigger()
    assert not ran.wait(1.5)            # autofill still at work
    busy["now"] = False
    assert ran.wait(3)


def test_the_scanner_wakes_the_finder_after_autofill(cfg):
    from loft.scanner import Scanner
    s = Scanner(cfg)
    assert isinstance(s.finder, coverfinder.CoverFinder)
    s.filler.running = True
    assert s.finder.busy()
    s.filler.running = False
    assert not s.finder.busy()


def test_a_book_that_keeps_failing_goes_last_then_is_set_aside(cfg, book, web):
    covers, _, _ = web
    stuck_isbn, good_isbn = "9780261103344", ISBN
    covers[f"https://covers.openlibrary.org/b/isbn/{stuck_isbn}-L.jpg?default=false"] = OSError("500 from archive.org")
    covers[ISBN_URL] = jpg((200, 30, 30), (60, 90))
    stuck, good = book("Stuck", isbn=stuck_isbn), book("Good", isbn=good_isbn)
    assert coverfinder.run(cfg, pause=0) == 0            # stuck first: the pass stops there
    assert coverfinder.run(cfg, pause=0) == 1            # now it goes last: the next book gets its cover
    assert row(cfg, good)["has_cover"] == 1
    coverfinder.run(cfg, pause=0)                        # a third failure: set aside like a book not found
    assert stuck not in coverfinder.wanting(cfg)
    assert stuck in coverfinder.wanting(cfg, now=time.time() + 31 * 86400)


def test_books_left_waiting_get_covers_once_autofill_is_off(cfg, book, web):
    bid = book()
    with session(cfg.db_path) as con:
        con.execute("INSERT INTO autofill(book_id, state) VALUES (?, 'waiting')", (bid,))
    libsettings.update_library(cfg, {"auto_lookup": False})
    assert bid in coverfinder.wanting(cfg)
