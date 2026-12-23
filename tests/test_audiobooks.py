"""LibriVox audiobooks inside Loft: kept apart from the library's own lists, on each listener's own."""

import json
import sqlite3
import time

import pytest

from loft.db import session


def add_audiobook(cfg, title="The Secret Garden", tracks=3, seconds=600.0, item=None) -> int:
    """A kept LibriVox recording: a book with chapters and no files."""
    now = time.time()
    with session(cfg.db_path) as con:
        bid = con.execute(
            "INSERT INTO books(title, sort_title, authors, author_sort, added_at, updated_at, title_from_name, "
            "source, source_id) VALUES (?, ?, ?, ?, ?, ?, 0, 'librivox', ?)",
            (title, title.casefold(), json.dumps(["Frances Hodgson Burnett"]), "Burnett, Frances Hodgson",
             now, now, item or f"item_{title.replace(' ', '_').casefold()}")).lastrowid
        for n in range(tracks):
            con.execute("INSERT INTO audio_tracks(book_id, number, title, seconds, url, readers) VALUES (?,?,?,?,?,?)",
                        (bid, n, f"Chapter {n + 1}", seconds, f"https://archive.org/download/x/{n}.mp3",
                         json.dumps(["Karen Savage"])))
    return bid


def _ids(books):
    return {b["id"] for b in books}


def _row_ids(home):
    books = [b for row in home["rows"] for b in row.get("books", []) + row.get("picks", [])
             + [c for t in row.get("tiles", []) for c in t["covers"]]]
    return {b["id"] for b in books} | ({home["hero"]["id"]} if home["hero"] else set())


def test_book_card_says_audio(cfg, add):
    from loft.library import book_card
    ebook = add("A Garden Book")
    audio = add_audiobook(cfg)
    with session(cfg.db_path) as con:
        assert book_card(con.execute("SELECT * FROM books WHERE id = ?", (audio,)).fetchone())["audio"] is True
        assert book_card(con.execute("SELECT * FROM books WHERE id = ?", (ebook,)).fetchone())["audio"] is False


def test_audiobook_left_out_of_library_lists(client, cfg, add):
    ebook = add("A Garden Book", tags=("Gardens",))
    add("Another Garden", tags=("Gardens",))
    add("Third Garden", tags=("Gardens",))
    audio = add_audiobook(cfg)
    with session(cfg.db_path) as con:   # an audiobook carrying the same tag must not make or join genre rows
        con.execute("UPDATE books SET tags = ? WHERE id = ?", (json.dumps(["Gardens"]), audio))

    home = client.get("/api/home").json()
    assert ebook in _row_ids(home) and audio not in _row_ids(home)
    everything = client.get("/api/books", params={"limit": 200}).json()
    assert ebook in _ids(everything["books"]) and audio not in _ids(everything["books"])
    assert everything["total"] == len(everything["books"])
    for kind, value in (("tag", "Gardens"), ("author", "Frances Hodgson Burnett"), ("status", "unread")):
        listed = client.get("/api/books", params={"kind": kind, "value": value, "limit": 200}).json()
        assert audio not in _ids(listed["books"]), kind
    assert audio not in _ids(client.get("/api/search", params={"q": "secret garden"}).json())
    stacks = json.dumps(client.get("/api/stacks").json())
    assert f'"id": {audio},' not in stacks

    from loft import autofill, check, uploads
    checked = check.problems(cfg)["items"]
    assert audio not in {b["id"] for item in checked for b in ([item["book"]] if "book" in item else item.get("books", []))}
    autofill._enqueue(cfg)
    with session(cfg.db_path) as con:
        assert not con.execute("SELECT 1 FROM autofill WHERE book_id = ?", (audio,)).fetchone()
    assert uploads._same_as(cfg, "The Secret Garden", ["Frances Hodgson Burnett"]) == []


def test_audiobook_on_personal_lists(client, cfg):
    from loft import statuses
    audio = add_audiobook(cfg)
    me = client.get("/api/me").json()
    statuses.set_status(cfg, me["id"], audio, "reading")
    reading = client.get("/api/books", params={"kind": "status", "value": "reading"}).json()
    assert audio in _ids(reading["books"])
    shelf = client.post("/api/shelves", json={"name": "Listening"}).json()
    assert client.put(f"/api/shelves/{shelf['id']}/books/{audio}").status_code == 200
    on_shelf = client.get("/api/books", params={"kind": "shelf", "value": shelf["id"]}).json()
    assert audio in _ids(on_shelf["books"])


def test_scan_keeps_audiobooks(client, cfg, tmp_path):
    from loft.scanner import scan
    audio = add_audiobook(cfg)
    scan(cfg)
    scan(cfg)
    other = tmp_path / "more"
    other.mkdir()
    folders = [str(d) for d in cfg.books_dirs]
    assert client.patch("/api/library", json={"books_dirs": [*folders, str(other)]}).status_code == 200
    assert client.patch("/api/library", json={"books_dirs": folders}).status_code == 200
    with session(cfg.db_path) as con:
        assert con.execute("SELECT 1 FROM books WHERE id = ?", (audio,)).fetchone()
        assert con.execute("SELECT COUNT(*) FROM audio_tracks WHERE book_id = ?", (audio,)).fetchone()[0] == 3


def test_migration_adds_source_to_old_database(tmp_path):
    from loft.db import connect
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.executescript("""CREATE TABLE books (id INTEGER PRIMARY KEY, title TEXT NOT NULL, sort_title TEXT NOT NULL,
        authors TEXT NOT NULL DEFAULT '[]', author_sort TEXT NOT NULL DEFAULT '', series TEXT NOT NULL DEFAULT '',
        series_index REAL, description TEXT NOT NULL DEFAULT '', publisher TEXT NOT NULL DEFAULT '',
        published TEXT NOT NULL DEFAULT '', language TEXT NOT NULL DEFAULT '', tags TEXT NOT NULL DEFAULT '[]',
        calibre_id INTEGER, cover_color TEXT, has_cover INTEGER NOT NULL DEFAULT 0, added_at REAL NOT NULL,
        updated_at REAL NOT NULL);
        INSERT INTO books(title, sort_title, added_at, updated_at) VALUES ('Old', 'old', 1, 1);""")
    old.commit()
    old.close()
    con = connect(path)
    row = con.execute("SELECT source, source_id FROM books").fetchone()
    assert (row["source"], row["source_id"]) == ("", None)
    con.execute("INSERT INTO books(title, sort_title, added_at, updated_at, source, source_id) "
                "VALUES ('A', 'a', 1, 1, 'librivox', 'x')")
    with pytest.raises(sqlite3.IntegrityError):
        con.execute("INSERT INTO books(title, sort_title, added_at, updated_at, source, source_id) "
                    "VALUES ('B', 'b', 1, 1, 'librivox', 'x')")
    con.close()


# ---------- listening: the place, the status, the loan ----------

def _me(client):
    return client.get("/api/me").json()["id"]


def test_listening_saves_place_and_starts_reading(client, cfg):
    audio = add_audiobook(cfg, tracks=3, seconds=600)
    r = client.put(f"/api/books/{audio}/listening", json={"track": 1, "seconds": 300, "speed": 1.25})
    assert r.status_code == 200, r.text
    assert r.json() == {"track": 1, "seconds": 300.0, "speed": 1.25, "finished": False}
    assert client.get(f"/api/books/{audio}/status").json()["status"] == "reading"
    book = client.get(f"/api/books/{audio}").json()
    assert book["loan"]["mine"] is not None
    assert book["progress"]["position"] == pytest.approx(900 / 1800)
    home = client.get("/api/home").json()
    assert home["hero"]["id"] == audio and home["hero"]["audio"] is True and home["hero_kind"] == "continue"


def test_listening_to_the_end_finishes_and_returns(client, cfg):
    audio = add_audiobook(cfg, tracks=2, seconds=600)
    client.put(f"/api/books/{audio}/listening", json={"track": 0, "seconds": 10})
    r = client.put(f"/api/books/{audio}/listening", json={"track": 1, "seconds": 595})
    assert r.json()["finished"] is True
    assert client.get(f"/api/books/{audio}/status").json()["status"] == "finished"
    assert client.get(f"/api/books/{audio}").json()["loan"]["mine"] is None
    card = client.get("/api/me/loans").json()
    assert [b["id"] for b in card["returned"]] == [audio] and card["returned"][0]["how"] == "finished"


def test_listening_older_save_loses(client, cfg):
    audio = add_audiobook(cfg)
    client.put(f"/api/books/{audio}/listening", json={"track": 2, "seconds": 5, "at": time.time()})
    client.put(f"/api/books/{audio}/listening", json={"track": 0, "seconds": 5, "at": time.time() - 3600})
    assert client.get(f"/api/books/{audio}").json()["audio"]["place"]["track"] == 2


def test_listening_rejects_bad_places(client, cfg, add):
    audio = add_audiobook(cfg, tracks=3)
    for body in ({"track": -1, "seconds": 0}, {"track": 3, "seconds": 0}, {"track": 0, "seconds": -5},
                 {"track": 0, "seconds": 1, "speed": 0}, {"track": 0, "seconds": 1, "speed": 100},
                 {"track": 0, "seconds": "x"}):
        assert client.put(f"/api/books/{audio}/listening", json=body).status_code in (400, 422), body
    assert client.put(f"/api/books/{add('An Ebook')}/listening", json={"track": 0, "seconds": 1}).status_code == 404
    assert client.put("/api/books/99999/listening", json={"track": 0, "seconds": 1}).status_code == 404
    # past the end of a chapter: kept at its end
    assert client.put(f"/api/books/{audio}/listening", json={"track": 0, "seconds": 9999}).json()["seconds"] == 600.0


def test_book_page_has_audio_and_place(client, cfg, add):
    audio = add_audiobook(cfg, tracks=2, seconds=100)
    book = client.get(f"/api/books/{audio}").json()
    assert book["source"] == "librivox" and book["files"] == []
    assert book["audio"]["seconds"] == 200.0 and book["audio"]["place"] is None
    assert book["audio"]["tracks"][1] == {"number": 1, "title": "Chapter 2", "seconds": 100.0,
                                          "url": "https://archive.org/download/x/1.mp3", "readers": ["Karen Savage"]}
    client.put(f"/api/books/{audio}/listening", json={"track": 1, "seconds": 20, "speed": 1.5})
    assert client.get(f"/api/books/{audio}").json()["audio"]["place"] == {"track": 1, "seconds": 20.0, "speed": 1.5,
                                                                          "finished": False}
    ebook = client.get(f"/api/books/{add('An Ebook')}").json()
    assert ebook["audio"] is False and ebook["source"] == ""


def test_ebook_progress_route_refuses_audiobook(client, cfg):
    audio = add_audiobook(cfg)
    assert client.put(f"/api/books/{audio}/progress", json={"file_id": 0, "page": 1, "pages": 3}).status_code == 400


def test_me_says_listen(client):
    assert client.get("/api/me").json()["listen"] is True
    client.patch("/api/library", json={"online_lookups": False})
    assert client.get("/api/me").json()["listen"] is False


def test_librivox_routes_off_with_lookups(client):
    client.patch("/api/library", json={"online_lookups": False})
    assert client.get("/api/librivox/search", params={"q": "garden"}).status_code == 404
    assert client.post("/api/librivox/secret_garden_librivox").status_code == 404


def test_librivox_routes(client, cfg, monkeypatch):
    from loft import librivox
    monkeypatch.setattr(librivox, "search", lambda cfg_, q, page=1, lang="": {"results": [], "page": page, "more": False, "q": q})
    monkeypatch.setattr(librivox, "keep", lambda cfg_, item: add_audiobook(cfg_, item=item))
    assert client.get("/api/librivox/search", params={"q": "garden", "page": 2}).json() == \
        {"results": [], "page": 2, "more": False, "q": "garden"}
    bid = client.post("/api/librivox/secret_garden_librivox").json()["book_id"]
    assert client.get(f"/api/books/{bid}").json()["source"] == "librivox"

    def broken(cfg_, item):
        raise librivox.LookupFailed("LibriVox didn’t answer")
    monkeypatch.setattr(librivox, "keep", broken)
    r = client.post("/api/librivox/other_item")
    assert r.status_code == 502 and "LibriVox" in r.json()["detail"]


def test_merge_refuses_audiobooks(client, cfg, add):
    audio = add_audiobook(cfg)
    ebook = add("An Ebook")
    assert client.post(f"/api/books/{ebook}/merge", json={"other": audio}).status_code == 400
    assert client.post(f"/api/books/{audio}/merge", json={"other": ebook}).status_code == 400


def test_your_audiobooks(client, cfg, add):
    started = add_audiobook(cfg, title="Started", tracks=2, seconds=100, item="a")
    finished = add_audiobook(cfg, title="Done", tracks=1, seconds=100, item="b")
    add_audiobook(cfg, title="Someone else's", item="c")
    add("An Ebook")
    client.put(f"/api/books/{finished}/listening", json={"track": 0, "seconds": 100, "at": time.time() - 60})
    client.put(f"/api/books/{started}/listening", json={"track": 1, "seconds": 40})
    mine = client.get("/api/listening").json()
    assert [b["id"] for b in mine] == [started, finished]
    assert mine[0]["audio"] is True and mine[0]["seconds"] == 200.0
    assert mine[0]["place"] == {"track": 1, "seconds": 40.0, "speed": 1.0, "finished": False}
    assert mine[0]["status"] == "reading" and mine[1]["status"] == "finished"
    assert mine[0]["position"] == pytest.approx(140 / 200) and mine[1]["position"] == 1.0


def test_old_place_saved_late_does_not_undo_a_finish(client, cfg):
    """A device that loaded the book before it was finished elsewhere sends its old place, dated when
    it was loaded: the finish stands."""
    audio = add_audiobook(cfg, tracks=2, seconds=600)
    loaded = time.time() - 60
    client.put(f"/api/books/{audio}/listening", json={"track": 1, "seconds": 595})
    client.put(f"/api/books/{audio}/listening", json={"track": 0, "seconds": 0, "at": loaded})
    assert client.get(f"/api/books/{audio}/status").json()["status"] == "finished"
    assert client.get(f"/api/books/{audio}").json()["loan"]["mine"] is None


def test_chapter_of_unknown_length_keeps_its_place(client, cfg):
    """archive.org sometimes gives no length: the place isn't cut to 0, and starting the last chapter
    doesn't finish the book."""
    audio = add_audiobook(cfg, tracks=3, seconds=0)
    r = client.put(f"/api/books/{audio}/listening", json={"track": 2, "seconds": 3})
    assert r.json() == {"track": 2, "seconds": 3.0, "speed": 1.0, "finished": False}
    assert client.put(f"/api/books/{audio}/listening", json={"track": 0, "seconds": 120}).json()["seconds"] == 120.0
    assert client.get(f"/api/books/{audio}/status").json()["status"] == "reading"


def test_player_fills_in_an_unknown_chapter_length(client, cfg):
    audio = add_audiobook(cfg, tracks=2, seconds=0)
    client.put(f"/api/books/{audio}/listening", json={"track": 0, "seconds": 10, "length": 1200.5})
    tracks = client.get(f"/api/books/{audio}").json()["audio"]["tracks"]
    assert [t["seconds"] for t in tracks] == [1200.5, 0]
    # a known length is archive.org's, not the player's
    client.put(f"/api/books/{audio}/listening", json={"track": 0, "seconds": 10, "length": 5})
    assert client.get(f"/api/books/{audio}").json()["audio"]["tracks"][0]["seconds"] == 1200.5
    # then the last chapter finishes the book as usual
    client.put(f"/api/books/{audio}/listening", json={"track": 1, "seconds": 10, "length": 300})
    assert client.put(f"/api/books/{audio}/listening", json={"track": 1, "seconds": 299}).json()["finished"] is True
    for bad in (-1, 0, 10 ** 9):
        r = client.put(f"/api/books/{audio}/listening", json={"track": 0, "seconds": 1, "length": bad})
        assert r.status_code in (400, 422), bad
