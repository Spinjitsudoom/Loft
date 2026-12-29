"""Leaving Calibre: its books become ordinary Loft books, filed the way Loft files them, and its files go."""

import json

import pytest

from loft import leavecalibre
from loft.db import session
from loft.scanner import scan

BOOKS = [
    {"id": 7, "title": "It", "authors": ["Stephen King"], "cover": True, "series": "Derry", "series_index": 1.0,
     "tags": ["Horror"], "comment": "<p>A clown.</p>", "formats": ["PDF", "EPUB"]},
    {"id": 9, "title": "Carrie: A Novel", "authors": ["Stephen King"]},
]


@pytest.fixture
def cal(cfg, make_calibre_db):
    root = cfg.books_dirs[0]
    make_calibre_db(root, BOOKS)
    (root / "Stephen King" / "It (7)" / "metadata.opf").write_text("<package/>")
    (root / "Stephen King" / "Carrie_ A Novel (9)" / "metadata.opf").write_text("<package/>")
    (root / "metadata_db_prefs_backup.json").write_text("{}")
    (root / "Gone (12)").mkdir()                     # a folder Calibre listed whose book file is missing
    (root / "Gone (12)" / "metadata.opf").write_text("<package/>")
    scan(cfg)
    return root


def _books(cfg):
    with session(cfg.db_path) as con:
        return {r["title"]: dict(r) for r in con.execute("SELECT * FROM books")}


def _paths(cfg, book_id):
    with session(cfg.db_path) as con:
        return sorted(r["path"] for r in con.execute("SELECT path FROM book_files WHERE book_id = ?", (book_id,)))


def test_it_lists_folders_that_hold_a_calibre_library(cfg, cal):
    assert leavecalibre.libraries(cfg) == [{"root": str(cal), "books": 2}]


def test_books_are_filed_the_loft_way_and_keep_their_details(cfg, cal):
    before = _books(cfg)
    result = leavecalibre.leave(cfg, str(cal))
    assert result["moved"] == 3 and result["failed"] == []
    after = _books(cfg)
    it = after["It"]
    assert it["id"] == before["It"]["id"]
    assert it["calibre_id"] is None
    assert (it["series"], it["tags"], it["has_cover"]) == ("Derry", json.dumps(["Horror"]), 1)
    assert {"title", "authors", "series", "series_index", "description", "tags", "cover"} <= set(json.loads(it["locked"]))
    assert _paths(cfg, it["id"]) == [str(cal / "Stephen King" / "It" / "It.epub"),
                                     str(cal / "Stephen King" / "It" / "It.pdf")]
    carrie = after["Carrie: A Novel"]
    assert _paths(cfg, carrie["id"]) == [str(cal / "Stephen King" / "Carrie A Novel" / "Carrie A Novel.pdf")]


def test_calibres_own_files_and_folders_are_gone(cfg, cal):
    leavecalibre.leave(cfg, str(cal))
    assert not (cal / "metadata.db").exists()
    assert not (cal / "metadata_db_prefs_backup.json").exists()
    assert list(cal.rglob("metadata.opf")) == [] and list(cal.rglob("cover.jpg")) == []
    assert not (cal / "Stephen King" / "It (7)").exists() and not (cal / "Gone (12)").exists()
    assert leavecalibre.libraries(cfg) == []


def test_a_scan_afterwards_changes_nothing(cfg, cal):
    leavecalibre.leave(cfg, str(cal))
    before = _books(cfg)
    scan(cfg)
    assert _books(cfg) == before


def test_other_files_in_a_calibre_folder_are_left_where_they_are(cfg, cal):
    extra = cal / "Stephen King" / "It (7)" / "readme.nfo"
    extra.write_text("mine")
    result = leavecalibre.leave(cfg, str(cal))
    assert extra.exists()
    assert not (extra.parent / "metadata.opf").exists() and not (extra.parent / "cover.jpg").exists()
    assert result["left"] == [str(extra.parent)]


def test_a_file_that_cant_be_moved_keeps_calibres_library(cfg, cal, monkeypatch):
    real = leavecalibre._move_new

    def flaky(source, target):
        if source.suffix == ".epub":
            raise OSError(13, "Permission denied")
        return real(source, target)
    monkeypatch.setattr(leavecalibre, "_move_new", flaky)
    result = leavecalibre.leave(cfg, str(cal))
    assert [f["path"].endswith(".epub") for f in result["failed"]] == [True]
    assert (cal / "metadata.db").exists()
    assert _books(cfg)["It"]["calibre_id"] == 7          # tried again next time
    monkeypatch.setattr(leavecalibre, "_move_new", real)
    assert leavecalibre.leave(cfg, str(cal))["failed"] == []
    assert not (cal / "metadata.db").exists()


def test_only_a_books_folder_with_a_calibre_library(cfg, cal, tmp_path):
    with pytest.raises(ValueError):
        leavecalibre.leave(cfg, str(tmp_path))


def test_routes(client, cfg):
    root = cfg.books_dirs[0]
    assert client.get("/api/calibre").json() == [{"root": str(root), "books": 1}]
    r = client.post("/api/calibre/leave", json={"root": str(root)})
    assert r.status_code == 200 and r.json()["failed"] == []
    assert client.get("/api/calibre").json() == []
    assert client.post("/api/calibre/leave", json={"root": str(root)}).status_code == 400
    client.post("/api/users", json={"username": "sam", "password": "samsamsam"})
    client.post("/api/login", json={"username": "sam", "password": "samsamsam"})
    assert client.get("/api/calibre").status_code == 403
