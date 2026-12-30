import json
import time

import pytest

from loft import library, removing
from loft.db import session
from loft.scanner import scan


def _book(cfg, title):
    with session(cfg.db_path) as con:
        row = con.execute("SELECT id FROM books WHERE title = ?", (title,)).fetchone()
        return row["id"] if row else None


def _files(cfg, book_id):
    with session(cfg.db_path) as con:
        return {r["format"]: r["id"] for r in con.execute(
            "SELECT id, format FROM book_files WHERE book_id = ?", (book_id,))}


@pytest.fixture
def two_formats(cfg, make_pdf, make_epub):
    root = cfg.books_dirs[0]
    folder = root / "Ann Writer" / "Gone"
    folder.mkdir(parents=True)
    make_pdf(folder / "Gone.pdf", title="Gone", author="Ann Writer")
    make_epub(folder / "Gone.epub", title="Gone", author="Ann Writer")
    make_pdf(root / "Stays.pdf", title="Stays", author="B")
    scan(cfg)
    with session(cfg.db_path) as con:      # two books until they're merged into one with both formats
        ids = [r["book_id"] for r in con.execute(
            "SELECT book_id FROM book_files WHERE path LIKE ? ORDER BY format", (str(folder) + "%",))]
    if len(set(ids)) == 2:
        library.merge_books(cfg, ids[0], ids[1])
    return folder


def test_deleting_one_format_keeps_the_book(cfg, two_formats):
    bid = _book(cfg, "Gone")
    files = _files(cfg, bid)
    assert len(files) == 2, "the PDF and EPUB are one book"
    result = removing.delete_files(cfg, bid, [files["pdf"]])
    assert result == {"deleted": ["Gone.pdf"], "book_gone": False}
    assert not (two_formats / "Gone.pdf").exists()
    assert (two_formats / "Gone.epub").exists()
    assert _files(cfg, bid).keys() == {"epub"}


def test_deleting_every_file_deletes_the_book_and_its_empty_folders(cfg, two_formats):
    bid = _book(cfg, "Gone")
    result = removing.delete_files(cfg, bid, list(_files(cfg, bid).values()))
    assert result["book_gone"] is True
    assert sorted(result["deleted"]) == ["Gone.epub", "Gone.pdf"]
    assert _book(cfg, "Gone") is None
    assert not two_formats.exists() and not two_formats.parent.exists()
    assert cfg.books_dirs[0].is_dir() and _book(cfg, "Stays")
    with session(cfg.db_path) as con:
        row = con.execute("SELECT text, book_title, details FROM activity WHERE kind = 'books.removed'").fetchone()
    assert (row["text"], row["book_title"]) == ("deleted", "Gone")
    assert sorted(json.loads(row["details"])["fields"]) == ["Gone.epub", "Gone.pdf"]
    scan(cfg)
    assert _book(cfg, "Gone") is None


def test_a_folder_with_other_files_is_kept(cfg, two_formats):
    (two_formats / "notes.txt").write_text("mine")
    bid = _book(cfg, "Gone")
    removing.delete_files(cfg, bid, list(_files(cfg, bid).values()))
    assert (two_formats / "notes.txt").exists()


def test_delete_book_removes_all_its_files(cfg, two_formats):
    bid = _book(cfg, "Gone")
    assert removing.delete_book(cfg, bid)["book_gone"] is True
    assert _book(cfg, "Gone") is None and not two_formats.exists()


def test_a_file_from_another_book_is_refused(cfg, two_formats):
    gone, stays = _book(cfg, "Gone"), _book(cfg, "Stays")
    other = next(iter(_files(cfg, stays).values()))
    with pytest.raises(ValueError):
        removing.delete_files(cfg, gone, [other])
    assert (cfg.books_dirs[0] / "Stays.pdf").exists()
    with pytest.raises(LookupError):
        removing.delete_files(cfg, 999999, [other])


def test_a_file_that_cant_be_deleted_keeps_the_book(cfg, two_formats, monkeypatch):
    bid = _book(cfg, "Gone")
    files = _files(cfg, bid)
    real = type(two_formats).unlink

    def unlink(self, missing_ok=False):
        if self.suffix == ".epub":
            raise PermissionError(13, "Access is denied")
        return real(self, missing_ok=missing_ok)
    monkeypatch.setattr(type(two_formats), "unlink", unlink)
    with pytest.raises(ValueError, match="Gone.epub"):
        removing.delete_files(cfg, bid, [files["pdf"], files["epub"]])
    assert _book(cfg, "Gone") == bid, "the book stays with the file that's left"
    assert _files(cfg, bid).keys() == {"epub"}


def test_a_calibre_books_listing_is_set_aside(cfg, two_formats):
    bid = _book(cfg, "Gone")
    with session(cfg.db_path) as con:
        con.execute("UPDATE books SET calibre_id = 4 WHERE id = ?", (bid,))
    removing.delete_book(cfg, bid)
    with session(cfg.db_path) as con:
        keys = {r["key"] for r in con.execute("SELECT key FROM check_ignored WHERE kind = 'calibre_missing'")}
    assert str(two_formats / "Gone.pdf") in keys and str(two_formats / "Gone.epub") in keys


def test_a_kept_recording_is_only_taken_out_of_the_library(cfg):
    with session(cfg.db_path) as con:
        bid = con.execute(
            "INSERT INTO books(title, sort_title, authors, author_sort, added_at, updated_at, source, source_id) "
            "VALUES ('Heard', 'heard', ?, 'R', ?, ?, 'librivox', 'heard_librivox')",
            (json.dumps(["R"]), time.time(), time.time())).lastrowid
    assert removing.delete_book(cfg, bid) == {"deleted": [], "book_gone": True}
    assert _book(cfg, "Heard") is None


def test_delete_routes(client, cfg):
    from test_api import book_id
    bid = book_id(client, "Tale")
    f = client.get(f"/api/books/{bid}").json()["files"][0]
    assert f["name"].endswith("." + f["format"]), "the edit page names each file"
    fid = f["id"]
    assert client.request("DELETE", f"/api/books/{bid}/files", json={"files": [999999]}).status_code == 400
    r = client.request("DELETE", f"/api/books/{bid}/files", json={"files": [fid]})
    assert r.status_code == 200 and r.json()["deleted"]
    assert client.delete("/api/books/999999").status_code == 404
    other = book_id(client, "Three Pages")
    assert client.delete(f"/api/books/{other}").json()["book_gone"] is True
    assert client.get(f"/api/books/{other}").status_code == 404
    client.post("/api/users", json={"username": "sam", "password": "samsamsam"})
    client.post("/api/login", json={"username": "sam", "password": "samsamsam"})
    assert client.delete(f"/api/books/{bid}").status_code == 403
