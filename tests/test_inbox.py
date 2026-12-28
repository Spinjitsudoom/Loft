"""The inbox: batches of books dropped in a folder, worked out and filed by Loft."""
import time
import zipfile
from pathlib import Path

import pytest

from conftest import png
from loft import comicvine, inbox, libsettings, lookups, metron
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


# ---------- filing, and copies ----------

import json  # noqa: E402
import os  # noqa: E402

from loft.db import session  # noqa: E402


def book_row(cfg, book_id):
    with session(cfg.db_path) as con:
        return dict(con.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone())


def files_of(cfg, book_id):
    with session(cfg.db_path) as con:
        return [dict(r) for r in con.execute("SELECT * FROM book_files WHERE book_id = ? ORDER BY id", (book_id,))]


def row(cfg, row_id):
    with session(cfg.db_path) as con:
        return dict(con.execute("SELECT * FROM inbox WHERE id = ?", (row_id,)).fetchone())


def details(title="Spirit Eyes", authors=("Lynn Hones",), **more):
    return {"title": title, "authors": list(authors), "series": "", "series_index": None, "description": "",
            "publisher": "", "published": "", "language": "", "tags": [], **more}


def test_book_filed_under_author_and_title(cfg, box, make_epub):
    p = make_epub(box / f"{HASH}.epub", title="Spirit Eyes", author="Lynn Hones")
    rid = inbox.remember(cfg, p, "epub")
    bid = inbox.file_one(cfg, rid, details(), locked=[])
    target = cfg.books_dirs[0] / "Lynn Hones" / "Spirit Eyes" / "Spirit Eyes.epub"
    assert target.is_file() and not p.exists()
    b = book_row(cfg, bid)
    assert b["title"] == "Spirit Eyes" and json.loads(b["locked"]) == []
    assert files_of(cfg, bid)[0]["path"] == str(target) and files_of(cfg, bid)[0]["root"] == str(cfg.books_dirs[0])
    assert row(cfg, rid)["state"] == "filed"
    with session(cfg.db_path) as con:
        assert con.execute("SELECT state FROM autofill WHERE book_id = ?", (bid,)).fetchone()["state"] == "waiting"


def test_comic_filed_under_series(cfg):
    up = cfg.books_dirs[0]
    d = details("Valor #3", [], series="Valor", series_index=3.0)
    assert inbox.destination(up, d, True, "cbz") == up / "Valor" / "Valor #003.cbz"
    d = details("Approved for Adoption #5", [], series="Approved for Adoption", series_index=5.0)
    assert inbox.destination(up, d, True, "cbz", volume=2) == \
        up / "Approved for Adoption v2" / "Approved for Adoption v2 #005.cbz"
    assert inbox.destination(up, details("X", [], series="Saga", series_index=12.5), True, "cbr") == up / "Saga" / "Saga #012.5.cbr"
    assert inbox.destination(up, details("Annual", [], series="Valor"), True, "cbz") == up / "Valor" / "Annual.cbz"


def test_extension_follows_the_content(cfg, box, make_cbz):
    p = make_cbz(box / f"{HASH}.cbr")
    rid = inbox.remember(cfg, p, "cbz")
    bid = inbox.file_one(cfg, rid, details("Valor #3", [], series="Valor", series_index=3.0), locked=[])
    assert files_of(cfg, bid)[0]["path"].endswith("Valor #003.cbz")


def test_taken_names_get_a_number(cfg, box, make_epub):
    first = make_epub(box / "a.epub", title="Spirit Eyes", author="Lynn Hones")
    second = make_epub(box / "b.epub", title="Spirit Eyes", author="Lynn Hones", description="other")
    inbox.file_one(cfg, inbox.remember(cfg, first, "epub"), details(), locked=[])
    bid = inbox.file_one(cfg, inbox.remember(cfg, second, "epub"), details(), locked=[])
    folder = cfg.books_dirs[0] / "Lynn Hones" / "Spirit Eyes"
    assert (folder / "Spirit Eyes.epub").is_file() and (folder / "Spirit Eyes (2).epub").is_file()
    assert files_of(cfg, bid)[0]["path"] == str(folder / "Spirit Eyes (2).epub")


def test_failed_move_keeps_the_original(cfg, box, make_epub, monkeypatch):
    p = make_epub(box / f"{HASH}.epub", title="Spirit Eyes", author="Lynn Hones")
    rid = inbox.remember(cfg, p, "epub")

    def full(*a, **k):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(os, "rename", full)
    with pytest.raises(ValueError, match="No space left"):
        inbox.file_one(cfg, rid, details(), locked=[])
    assert p.is_file()
    assert row(cfg, rid)["state"] == "failed" and "No space left" in row(cfg, rid)["reason"]
    with session(cfg.db_path) as con:
        assert con.execute("SELECT COUNT(*) FROM books").fetchone()[0] == 0


@pytest.mark.parametrize("title", ["CON", "a/b", "..", "x" * 300, "<>:\"|?*"])
def test_names_are_safe(cfg, title):
    up = cfg.books_dirs[0]
    target = inbox.destination(up, details(title, ["../../etc"]), False, "epub")
    assert target.resolve().is_relative_to(up.resolve())
    assert all(len(part) <= 255 for part in target.parts)


def test_exact_copy_goes_to_copies(cfg, box, make_epub):
    p = make_epub(box / "a.epub", title="Spirit Eyes", author="Lynn Hones")
    bid = inbox.file_one(cfg, inbox.remember(cfg, p, "epub"), details(), locked=[])
    again = box / "again.epub"
    again.write_bytes((cfg.books_dirs[0] / "Lynn Hones" / "Spirit Eyes" / "Spirit Eyes.epub").read_bytes())
    assert inbox.find_copy(cfg, again, again.stat().st_size) == bid
    rid = inbox.remember(cfg, again, "epub")
    moved = inbox.to_copies(cfg, rid)
    assert moved == box / "Copies" / "again.epub" and moved.is_file() and not again.exists()
    assert row(cfg, rid)["state"] == "copy" and row(cfg, rid)["path"] == str(moved)


def test_same_book_other_format(cfg, box, make_epub):
    first = make_epub(box / "a.epub", title="Spirit Eyes", author="Lynn Hones")
    bid = inbox.file_one(cfg, inbox.remember(cfg, first, "epub"), details(), locked=[])
    other = box / f"{HASH}.azw3"
    other.write_bytes(b"\0" * 60 + b"BOOKMOBI" + b"\0" * 300)
    assert inbox.same_book(cfg, details(), False, Hints()) == bid
    assert inbox.same_book(cfg, details("Spirit Eyes", ["Somebody Else"]), False, Hints()) is None
    rid = inbox.remember(cfg, other, "azw3", same_book=bid)
    assert inbox.attach(cfg, rid) == bid
    paths = [f["path"] for f in files_of(cfg, bid)]
    assert paths[1] == str(cfg.books_dirs[0] / "Lynn Hones" / "Spirit Eyes" / "Spirit Eyes.azw3")
    with session(cfg.db_path) as con:
        assert con.execute("SELECT COUNT(*) FROM books").fetchone()[0] == 1


def test_same_comic_by_series_and_number(cfg, box, make_cbz):
    p = make_cbz(box / "a.cbz")
    bid = inbox.file_one(cfg, inbox.remember(cfg, p, "cbz"), details("Valor #3", [], series="Valor", series_index=3.0), locked=[])
    assert inbox.same_book(cfg, details("Valor #3", [], series="valor", series_index=3.0), True, Hints()) == bid
    assert inbox.same_book(cfg, details("Valor #4", [], series="Valor", series_index=4.0), True, Hints()) is None


def test_hand_filing_locks_only_what_was_seen(cfg, box, make_epub):
    p = make_epub(box / f"{HASH}.epub", title=HASH, author="")
    bid = inbox.file_one(cfg, inbox.remember(cfg, p, "epub"), details(), locked=["title", "authors"])
    assert sorted(json.loads(book_row(cfg, bid)["locked"])) == ["authors", "title"]


def test_credit_from_a_match_is_kept(cfg, box, make_cbz):
    p = make_cbz(box / "a.cbz")
    d = details("Valiant #477", ["Tom Tully"], series="Valiant", series_index=477.0,
                details_source="Comic Vine", details_link="https://comicvine.gamespot.com/v/4000-1/")
    bid = inbox.file_one(cfg, inbox.remember(cfg, p, "cbz"), d, locked=[])
    b = book_row(cfg, bid)
    assert b["details_source"] == "Comic Vine" and b["details_link"].startswith("https://comicvine")


# ---------- the pass ----------

T = 1_000_000.0


def states(cfg):
    with session(cfg.db_path) as con:
        return {Path(r["path"]).name: r["state"] for r in con.execute("SELECT path, state FROM inbox")}


def test_no_inbox_no_pass(cfg):
    assert inbox.run(cfg, now=T) == {}


def test_a_settled_file_is_filed_on_the_second_look(cfg, box, make_epub, online):
    make_epub(box / f"{HASH}.epub", title="Spirit Eyes", author="Lynn Hones")
    inbox.run(cfg, now=T)
    assert states(cfg) == {f"{HASH}.epub": "waiting"}
    inbox.run(cfg, now=T + 61)
    assert (cfg.books_dirs[0] / "Lynn Hones" / "Spirit Eyes" / "Spirit Eyes.epub").is_file()


def test_a_file_still_changing_waits(cfg, box, make_epub, online):
    p = make_epub(box / f"{HASH}.epub", title="Spirit Eyes", author="Lynn Hones")
    inbox.run(cfg, now=T)
    with p.open("ab") as f:
        f.write(b"more")
    inbox.run(cfg, now=T + 120)
    assert states(cfg)[p.name] == "waiting" and p.exists()
    inbox.run(cfg, now=T + 240)
    assert not p.exists()
    assert (cfg.books_dirs[0] / "Lynn Hones" / "Spirit Eyes" / "Spirit Eyes.epub").is_file()


def test_pass_sorts_every_kind(cfg, box, make_epub, online):
    first = make_epub(cfg.books_dirs[0] / "kept" / "kept.epub", title="Kept", author="Lynn Hones")
    from loft.scanner import scan
    scan(cfg)
    make_epub(box / "sure.epub", title="Spirit Eyes", author="Lynn Hones")
    comic(box / f"{HASH}.cbz", ["001.png", "002.png"])
    (box / "copy.epub").write_bytes(first.read_bytes())
    make_epub(box / "again.epub", title="Kept", author="Lynn Hones", isbn="9781925000719")
    (box / "notes.py").write_text("print('hi')\n")
    (box / "scan.djvu").write_bytes(b"AT&TFORM" + b"\0" * 100)
    (box / ".hidden.epub").write_bytes(first.read_bytes())
    (box / ".partial").mkdir()
    (box / ".partial" / "x.epub").write_bytes(first.read_bytes())
    inbox.run(cfg, now=T)
    counts = inbox.run(cfg, now=T + 61)
    got = states(cfg)
    assert got == {"sure.epub": "filed", f"{HASH}.cbz": "need", "copy.epub": "copy", "again.epub": "same",
                   "notes.py": "notbook", "scan.djvu": "cantopen"}
    assert (box / "Copies" / "copy.epub").is_file()
    assert counts["filed"] == 1 and counts["need"] == 1
    inbox.run(cfg, now=T + 200)
    assert states(cfg) == got                      # Copies/ isn't walked again


def test_same_bytes_twice_in_one_pass(cfg, box, make_epub, online):
    a = comic(box / "a.cbz", ["001.png"])
    (box / "b.cbz").write_bytes(a.read_bytes())
    inbox.run(cfg, now=T)
    inbox.run(cfg, now=T + 61)
    got = states(cfg)
    assert sorted(got.values()) == ["copy", "need"]


def test_pass_records_and_tells(cfg, box, make_epub, online):
    from loft.auth import create_user
    admin = create_user(cfg, "admin", "longpassword", admin=True)
    make_epub(box / "sure.epub", title="Spirit Eyes", author="Lynn Hones")
    comic(box / f"{HASH}.cbz", ["001.png"])
    inbox.run(cfg, now=T)
    inbox.run(cfg, now=T + 61)
    with session(cfg.db_path) as con:
        acts = [r["text"] for r in con.execute("SELECT text FROM activity WHERE kind = 'loft.inbox'")]
        notes = [(r["text"], r["link"]) for r in
                 con.execute("SELECT text, link FROM notifications WHERE user_id = ? AND kind = 'inbox'", (admin.id,))]
    assert acts == ["filed 1 book from the inbox"]
    assert notes == [("1 book in the inbox needs you", "#/inbox")]
    inbox.run(cfg, now=T + 200)                    # nothing new: no second entry or notification
    with session(cfg.db_path) as con:
        assert con.execute("SELECT COUNT(*) FROM notifications WHERE kind = 'inbox'").fetchone()[0] == 1
        assert con.execute("SELECT COUNT(*) FROM activity WHERE kind = 'loft.inbox'").fetchone()[0] == 1


def test_gone_files_are_forgotten(cfg, box, make_epub, online):
    p = comic(box / f"{HASH}.cbz", ["001.png"])
    inbox.run(cfg, now=T)
    inbox.run(cfg, now=T + 61)
    assert states(cfg) == {p.name: "need"}
    p.unlink()
    inbox.run(cfg, now=T + 200)
    assert states(cfg) == {}


def test_comics_wait_for_a_resting_database(cfg, box, online, comic_db):
    import time as _time
    comic(box / "Valor 003 (EC).cbz", ["001.png"])
    comicvine._limited_until = _time.time() + 3600
    inbox.run(cfg, now=T)
    inbox.run(cfg, now=T + 61)
    assert list(states(cfg).values()) == ["lookup"]
    assert inbox.comics_waiting(cfg)
    assert inbox.summary(cfg)["waiting_for"] == ["Comic Vine"]
    comicvine._limited_until = 0.0
    _, answers = online
    answers["found"] = [issue("Valor", 3, 1955, publisher="EC")]
    inbox.run(cfg, now=T + 200)
    assert list(states(cfg).values()) == ["filed"]
    assert not inbox.comics_waiting(cfg)


# ---------- routes ----------

def member_client(client):
    from starlette.testclient import TestClient
    assert client.post("/api/users", json={"username": "sam", "password": "samsamsam"}).status_code == 200
    other = TestClient(client.app)
    assert other.post("/api/login", json={"username": "sam", "password": "samsamsam"}).status_code == 200
    return other


def test_inbox_routes_for_admins_only(cfg, box, client, make_epub):
    rid = inbox.remember(cfg, make_epub(box / f"{HASH}.epub", title=HASH, author=""), "epub", state="need")
    sam = member_client(client)
    assert sam.get("/api/inbox").status_code == 403
    assert sam.post("/api/inbox/check").status_code == 403
    assert sam.delete(f"/api/inbox/{rid}").status_code == 403
    r = client.get("/api/inbox?state=need")
    assert r.status_code == 200
    body = r.json()
    assert body["summary"]["dir"] == str(box) and body["summary"]["counts"] == {"need": 1}
    assert [i["name"] for i in body["items"]] == [f"{HASH}.epub"]
    assert client.post("/api/inbox/check").status_code == 202


def test_file_it_route_locks_what_was_seen(cfg, box, client, make_epub):
    rid = inbox.remember(cfg, make_epub(box / f"{HASH}.epub", title=HASH, author=""), "epub", state="need")
    bad = client.post(f"/api/inbox/{rid}/file", json={"details": {"title": ""}, "locked": []})
    assert bad.status_code == 400
    assert client.post(f"/api/inbox/{rid}/file", json={"details": {"title": "Spirit Eyes"},
                                                       "locked": ["secret"]}).status_code == 400
    r = client.post(f"/api/inbox/{rid}/file", json={"details": {"title": "Spirit Eyes", "authors": ["Lynn Hones"]},
                                                    "locked": ["title", "authors"]})
    assert r.status_code == 200, r.text
    bid = r.json()["book_id"]
    assert sorted(json.loads(book_row(cfg, bid)["locked"])) == ["authors", "title"]
    with session(cfg.db_path) as con:
        e = con.execute("SELECT * FROM activity WHERE kind = 'books.inbox_filed'").fetchone()
    assert e["book_id"] == bid and e["text"] == "filed"


def test_delete_only_inside_the_inbox(cfg, box, client, make_epub, tmp_path):
    inside = make_epub(box / "x.epub", title="X", author="Y")
    rid = inbox.remember(cfg, inside, "epub", state="need")
    outside = make_epub(tmp_path / "outside.epub", title="X", author="Y")
    with session(cfg.db_path) as con:
        con.execute("INSERT INTO inbox(path, size, mtime, seen_at, state, fmt) VALUES (?, 1, 1, 1, 'need', 'epub')",
                    (str(outside),))
        bad = con.execute("SELECT id FROM inbox WHERE path = ?", (str(outside),)).fetchone()["id"]
    assert client.delete(f"/api/inbox/{bad}").status_code == 400
    assert client.post(f"/api/inbox/{bad}/copies").status_code == 400
    assert outside.is_file()
    assert client.delete(f"/api/inbox/{rid}").status_code == 204
    assert not inside.exists()
    assert client.delete(f"/api/inbox/{rid}").status_code == 404
    with session(cfg.db_path) as con:
        assert con.execute("SELECT text FROM activity WHERE kind = 'books.inbox_deleted'").fetchone()["text"] == \
            "deleted “x.epub” from the inbox"


def test_list_pages(cfg, box, client):
    for n in range(55):
        p = box / f"{n:02d}.cbz"
        p.write_bytes(b"PK")
        inbox.remember(cfg, p, "cbz", state="need")
    first = client.get("/api/inbox?state=need").json()
    assert (len(first["items"]), first["page"], first["pages"]) == (50, 1, 2)
    second = client.get("/api/inbox?state=need&page=2").json()
    assert len(second["items"]) == 5
    assert client.get("/api/inbox?state=nonsense").status_code == 400


def test_cover_attach_and_copies_routes(cfg, box, client, make_epub):
    first = make_epub(box / "a.epub", title="Spirit Eyes", author="Lynn Hones")
    bid = inbox.file_one(cfg, inbox.remember(cfg, first, "epub"), details(), locked=[])
    pic = comic(box / "pic.cbz", ["001.png"])
    pid = inbox.remember(cfg, pic, "cbz", state="need")
    r = client.get(f"/api/inbox/{pid}/cover?w=120")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    other = box / f"{HASH}.azw3"
    other.write_bytes(b"\0" * 60 + b"BOOKMOBI" + b"\0" * 300)
    oid = inbox.remember(cfg, other, "azw3", state="same", same_book=bid)
    listed = client.get("/api/inbox?state=same").json()["items"][0]
    assert listed["same_book"] == {"id": bid, "title": "Spirit Eyes"}
    assert client.post(f"/api/inbox/{oid}/attach").json() == {"book_id": bid}
    assert client.post(f"/api/inbox/{pid}/copies").status_code == 200
    assert (box / "Copies" / "pic.cbz").is_file()


def test_file_it_route_takes_a_comic_without_authors(cfg, box, client):
    rid = inbox.remember(cfg, comic(box / f"{HASH}.cbz", ["001.png"]), "cbz", state="need")
    r = client.post(f"/api/inbox/{rid}/file", json={"details": {"title": "Valor #3", "series": "Valor", "series_index": 3},
                                                    "locked": ["title", "series", "series_index"]})
    assert r.status_code == 200, r.text
    assert (cfg.books_dirs[0] / "Valor" / "Valor #003.cbz").is_file()


def test_comic_folders_only_name_later_volumes(cfg):
    up = cfg.books_dirs[0]
    d = details("Valor #3", [], series="Valor", series_index=3.0)
    assert inbox.destination(up, d, True, "cbz", volume=1) == up / "Valor" / "Valor #003.cbz"
    assert inbox.destination(up, d, True, "cbz", volume=1963) == up / "Valor" / "Valor #003.cbz"
    assert inbox.destination(up, d, True, "cbz", volume=2) == up / "Valor v2" / "Valor v2 #003.cbz"


def test_a_batch_folder_is_not_a_name(cfg, box):
    lone = comic(box / "Valor 003" / f"{HASH}.cbz", ["001.png"])
    assert "Valor 003" in inbox.names(lone, box, comic=True)
    many = [comic(box / "batch" / f"{n}{HASH[1:]}.cbz", ["001.png"]) for n in range(3)]
    assert "batch" not in inbox.names(many[0], box, comic=True)


def test_listing_says_which_files_have_a_cover(cfg, box, client):
    inbox.remember(cfg, comic(box / "pic.cbz", ["001.png"]), "cbz", state="need")
    other = box / f"{HASH}.azw3"
    other.write_bytes(b"\0" * 60 + b"BOOKMOBI" + b"\0" * 300)
    inbox.remember(cfg, other, "azw3", state="need")
    items = {i["name"]: i["has_cover"] for i in client.get("/api/inbox?state=need").json()["items"]}
    assert items == {"pic.cbz": True, f"{HASH}.azw3": False}


# ---------- after the final review ----------

def upload_files(cfg):
    return [p for p in cfg.books_dirs[0].rglob("*") if p.is_file()]


def test_a_copy_across_drives_never_leaves_a_stray(cfg, box, make_epub, monkeypatch):
    import errno
    import os
    p = make_epub(box / "a.epub", title="Spirit Eyes", author="Lynn Hones")
    rid = inbox.remember(cfg, p, "epub")

    def rename(a, b):
        raise OSError(errno.EXDEV, "Invalid cross-device link")
    real_unlink = Path.unlink

    def unlink(self, *a, **k):
        if self == p:
            raise PermissionError(13, "The file is in use by another process")
        return real_unlink(self, *a, **k)
    monkeypatch.setattr(os, "rename", rename)
    monkeypatch.setattr(Path, "unlink", unlink)
    with pytest.raises(ValueError, match="in use"):
        inbox.file_one(cfg, rid, details(), locked=[])
    assert p.is_file() and upload_files(cfg) == []
    assert row(cfg, rid)["state"] == "failed"


def test_a_file_dated_1980_is_still_being_copied(cfg, box, make_epub, online):
    import os
    p = make_epub(box / "a.epub", title="Spirit Eyes", author="Lynn Hones")
    os.utime(p, (315532800 - 10, 315532800 - 10))      # robocopy's stamp while it copies
    inbox.run(cfg, now=T)
    inbox.run(cfg, now=T + 61)
    assert states(cfg) == {"a.epub": "waiting"}


def test_a_lookup_failure_is_tried_again(cfg, box, make_epub, online, monkeypatch):
    from loft.openlibrary import LookupFailed
    asked, answers = online
    make_epub(box / "Spirit Eyes - Lynn Hones" / f"{HASH}.epub", title=HASH, author="")

    def down(c, **q):
        raise LookupFailed("Open Library didn’t answer")
    monkeypatch.setattr(lookups, "search", down)
    inbox.run(cfg, now=T)
    inbox.run(cfg, now=T + 61)
    assert states(cfg) == {f"{HASH}.epub": "lookup"}
    assert not inbox.comics_waiting(cfg)               # a book waiting doesn't hold up comics
    monkeypatch.setattr(lookups, "search", lambda c, **q: [book("Spirit Eyes", ["Lynn Hones"])])
    inbox.run(cfg, now=T + 200)
    assert states(cfg) == {f"{HASH}.epub": "filed"}


def test_failed_files_are_tried_again_later(cfg, box, make_epub, online, monkeypatch):
    import errno
    import os
    make_epub(box / "a.epub", title="Spirit Eyes", author="Lynn Hones")
    real = os.rename
    calls = {"n": 0}

    def rename(a, b):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError(errno.EACCES, "Permission denied")
        return real(a, b)
    monkeypatch.setattr(os, "rename", rename)
    inbox.run(cfg, now=T)
    inbox.run(cfg, now=T + 61)
    assert states(cfg) == {"a.epub": "failed"}
    inbox.run(cfg, now=T + 200)
    assert states(cfg) == {"a.epub": "failed"}         # not straight away
    inbox.run(cfg, now=T + 61 + 3700)
    assert states(cfg) == {"a.epub": "filed"}


def test_a_full_disk_stops_the_pass(cfg, box, make_epub, online, monkeypatch):
    import errno
    import os
    make_epub(box / "a.epub", title="Spirit Eyes", author="Lynn Hones")
    make_epub(box / "b.epub", title="Other Eyes", author="Lynn Hones")

    def rename(a, b):
        raise OSError(errno.ENOSPC, "No space left on device")
    inbox.run(cfg, now=T)
    monkeypatch.setattr(os, "rename", rename)
    inbox.run(cfg, now=T + 61)
    assert sorted(states(cfg).values()) == ["failed", "waiting"]


def test_a_missing_upload_folder_touches_nothing(cfg, box, make_epub, online):
    import shutil
    make_epub(box / "a.epub", title="Spirit Eyes", author="Lynn Hones")
    inbox.run(cfg, now=T)
    shutil.rmtree(cfg.books_dirs[0])
    inbox.run(cfg, now=T + 61)
    assert states(cfg) == {"a.epub": "waiting"}


def test_a_refused_key_needs_you(cfg, box, online, comic_db, monkeypatch):
    def refused(c, **q):
        raise comicvine.KeyRefused("Comic Vine refused the API key")
    monkeypatch.setattr(lookups, "search", refused)
    comic(box / "Valor 003 (EC).cbz", ["001.png"])
    inbox.run(cfg, now=T)
    inbox.run(cfg, now=T + 61)
    r = list(inbox.listing(cfg, "need")["items"])[0]
    assert r["state"] == "need" and "refused" in r["reason"]
    assert not inbox.comics_waiting(cfg)


def test_a_file_back_after_filing_is_new(cfg, box, make_epub, online):
    import shutil
    p = make_epub(box / "a.epub", title="Spirit Eyes", author="Lynn Hones")
    inbox.run(cfg, now=T)
    inbox.run(cfg, now=T + 61)
    filed = cfg.books_dirs[0] / "Lynn Hones" / "Spirit Eyes" / "Spirit Eyes.epub"
    shutil.copy2(filed, p)                              # an interrupted copy, run again
    inbox.run(cfg, now=T + 200)
    inbox.run(cfg, now=T + 300)
    assert (box / "Copies" / "a.epub").is_file()


def test_copies_across_passes(cfg, box, online):
    a = comic(box / "a.cbz", ["001.png"])
    inbox.run(cfg, now=T)
    inbox.run(cfg, now=T + 61)
    (box / "b.cbz").write_bytes(a.read_bytes())
    inbox.run(cfg, now=T + 200)
    inbox.run(cfg, now=T + 300)
    assert states(cfg) == {"a.cbz": "need", "b.cbz": "copy"}


def test_hand_filing_refuses_a_copy(cfg, box, client, make_epub):
    first = make_epub(box / "a.epub", title="Spirit Eyes", author="Lynn Hones")
    inbox.file_one(cfg, inbox.remember(cfg, first, "epub"), details(), locked=[])
    again = box / "again.epub"
    again.write_bytes((cfg.books_dirs[0] / "Lynn Hones" / "Spirit Eyes" / "Spirit Eyes.epub").read_bytes())
    rid = inbox.remember(cfg, again, "epub", state="need")
    r = client.post(f"/api/inbox/{rid}/file", json={"details": {"title": "X", "authors": ["Y"]}, "locked": []})
    assert r.status_code == 400 and "same file" in r.json()["detail"]
    assert again.is_file()


def test_resting_database_rows_are_not_reopened(cfg, box, online, comic_db, monkeypatch):
    import time as _time
    comic(box / "Valor 003 (EC).cbz", ["001.png"])
    comicvine._limited_until = _time.time() + 3600
    inbox.run(cfg, now=T)
    inbox.run(cfg, now=T + 61)
    assert list(states(cfg).values()) == ["lookup"]
    opened = []
    real = inbox.identify
    monkeypatch.setattr(inbox, "identify", lambda *a, **k: opened.append(1) or real(*a, **k))
    inbox.run(cfg, now=T + 200)
    assert opened == []


def test_a_refused_key_among_answers_needs_you(cfg, box, comic_db, monkeypatch):
    def search(c, **q):
        q["failed"].append("Comic Vine")
        q["errors"].append(("Comic Vine", comicvine.KeyRefused("Comic Vine refused the API key")))
        return [book("Valor", ["Somebody"])]
    monkeypatch.setattr(lookups, "search", search)
    comic(box / "Valor 003 (EC).cbz", ["001.png"])
    inbox.run(cfg, now=T)
    inbox.run(cfg, now=T + 61)
    assert list(states(cfg).values()) == ["need"]


# ---------- uploading into the inbox ----------

def put(client, rel, body=b"PK\x03\x04 a comic"):
    return client.put("/api/inbox/upload", params={"path": rel}, content=body)


def everything(folder):
    return sorted(str(p.relative_to(folder)) for p in folder.rglob("*") if p.is_file())


def test_inbox_upload_saves_into_the_inbox(cfg, box, client):
    r = put(client, "1168000/abc.cbz")
    assert r.status_code == 200, r.text
    assert r.json() == {"path": "1168000/abc.cbz"}
    assert (box / "1168000" / "abc.cbz").read_bytes() == b"PK\x03\x04 a comic"
    assert everything(box) == ["1168000/abc.cbz"]


def test_inbox_upload_refuses_bad_paths(cfg, box, client, tmp_path):
    before = everything(tmp_path)
    for bad in ("../x.epub", "/etc/x.epub", "C:\\x.epub", "C:/x.epub", "a/../../x.epub", ".hidden/x.epub",
                "a/.x.epub", "", "a//", "\\\\srv\\share\\x.epub"):
        r = put(client, bad)
        assert r.status_code == 400, (bad, r.text)
        assert r.json()["detail"] == "That file’s path can’t be used."
    assert everything(tmp_path) == before


def test_inbox_upload_windows_names(cfg, box, client):
    r = put(client, 'a:b?/c<d>|"e*.epub')
    assert r.status_code == 200, r.text
    assert r.json() == {"path": "a_b_/c_d___e_.epub"}
    assert (box / "a_b_" / "c_d___e_.epub").exists()


def test_inbox_upload_never_overwrites(cfg, box, client):
    put(client, "x.epub", b"one")
    r = put(client, "x.epub", b"two")
    assert r.json() == {"path": "x (2).epub"}
    assert (box / "x.epub").read_bytes() == b"one"
    assert (box / "x (2).epub").read_bytes() == b"two"


def test_inbox_upload_empty_and_no_inbox(cfg, box, client):
    r = put(client, "x.epub", b"")
    assert r.status_code == 400 and r.json()["detail"] == "That file is empty"
    assert everything(box) == []
    libsettings.update_library(cfg, {"inbox_dir": ""})
    r = put(client, "x.epub")
    assert r.status_code == 400
    assert r.json()["detail"] == "Choose an inbox folder in Library settings first."


def test_inbox_upload_cut_off_leaves_nothing(cfg, box, client):
    def body():
        yield b"part of a file"
        raise ConnectionError("cut off")
    with pytest.raises((ConnectionError, BaseExceptionGroup)):
        client.put("/api/inbox/upload", params={"path": "cut/x.cbz"}, content=body())
    time.sleep(0.3)
    assert [p.name for p in box.rglob("*") if p.is_file()] == []


def test_inbox_upload_too_big(cfg, box, client, monkeypatch):
    from loft import uploads
    monkeypatch.setattr(uploads, "MAX_UPLOAD", 10)
    r = put(client, "big.cbz", b"x" * 11)
    assert r.status_code == 413
    assert [p.name for p in box.rglob("*") if p.is_file()] == []


def test_inbox_upload_admins_only(cfg, box, client):
    sam = member_client(client)
    assert put(sam, "x.epub").status_code == 403
    assert everything(box) == []


def test_inboxer_comes_back_for_files_that_were_waiting(cfg, box, make_epub, online, monkeypatch):
    """A fresh upload waits a moment before it's touched; the inbox then comes back for it by itself."""
    monkeypatch.setattr(inbox, "SETTLE", 0.5)
    make_epub(box / f"{HASH}.epub", title="Spirit Eyes", author="Lynn Hones")
    runner = inbox.Inboxer(cfg)
    runner.trigger()
    deadline = time.time() + 8
    while time.time() < deadline and states(cfg).get(f"{HASH}.epub") != "filed":
        time.sleep(0.2)
    assert states(cfg) == {f"{HASH}.epub": "filed"}


def test_inbox_upload_folder_clash_is_a_plain_refusal(cfg, box, client):
    put(client, "Book", b"a file called Book")
    r = put(client, "Book/x.epub")
    assert r.status_code == 400, r.text
    assert r.json()["detail"].startswith("Couldn’t save it")


def test_inbox_upload_missing_inbox_folder_is_not_made_again(cfg, box, client):
    box.rmdir()
    r = put(client, "a/x.epub")
    assert r.status_code == 400
    assert r.json()["detail"] == "The inbox folder isn’t there."
    assert not box.exists()


def test_inbox_upload_long_names_fit(cfg, box, client):
    name = "x" * 236 + ".epub"       # 241 characters: fine for a name, too long with a suffix added
    r = put(client, f"batch/{name}")
    assert r.status_code == 200, r.text
    assert (box / "batch" / name).is_file()


def test_inbox_upload_too_big_is_refused_before_anything_is_made(cfg, box, client, monkeypatch):
    from loft import uploads
    monkeypatch.setattr(uploads, "MAX_UPLOAD", 10)
    r = put(client, "deep/big.cbz", b"x" * 11)
    assert r.status_code == 413
    assert list(box.iterdir()) == []


def test_inbox_upload_writes_off_the_main_loop(cfg, box, client, monkeypatch):
    """A slow drive (a stalled network share) mustn't hold up everyone else's requests."""
    import asyncio
    import httpx
    monkeypatch.setattr(inbox, "write_chunk", lambda f, chunk: (time.sleep(1.0), f.write(chunk)))
    token = client.post("/api/login", json={"username": "admin", "password": "longpassword"}).json()["token"]

    async def race():
        transport = httpx.ASGITransport(app=client.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://loft") as ac:
            async def body():
                yield b"PK\x03\x04 slow"
            upload = asyncio.create_task(ac.put("/api/inbox/upload", params={"path": "slow.cbz"}, content=body(),
                                                headers={"authorization": f"Bearer {token}"}))
            await asyncio.sleep(0.3)
            started = time.monotonic()
            ping = await ac.get("/api/ping")
            waited = time.monotonic() - started
            done = await upload
            return ping.status_code, waited, done.status_code
    ping, waited, done = asyncio.run(race())
    assert (ping, done) == (200, 200)
    assert waited < 0.5


def test_inboxer_stops_coming_back_without_progress(cfg, box, make_epub, online, monkeypatch):
    """A file that never settles (a 1980 date) mustn't make the inbox re-read itself every minute."""
    import os
    monkeypatch.setattr(inbox, "SETTLE", 0.3)
    p = make_epub(box / f"{HASH}.epub", title="Spirit Eyes", author="Lynn Hones")
    os.utime(p, (315532800, 315532800))     # 1980-01-01, as old archives often are
    passes = []
    real = inbox.run
    monkeypatch.setattr(inbox, "run", lambda cfg, now=None: passes.append(1) or real(cfg, now))
    inbox.Inboxer(cfg).trigger()
    time.sleep(6)       # three comebacks' worth at SETTLE + 2
    assert len(passes) <= 2


# ---------- the cover decides ----------

def _covered(path, folder_name, cover: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(f"{folder_name}/01.jpg", cover)
        z.writestr(f"{folder_name}/02.jpg", cover)
    return path


def test_inbox_cover_match_makes_a_comic_sure(cfg, box, online, comic_db, monkeypatch):
    from test_covermatch import _art, _jpeg
    from loft import covermatch
    _, answers = online
    url = "https://comicvine.gamespot.com/a/uploads/uxm250.jpg"
    answers["found"] = [issue("Uncanny X-Men", 250, 1989, thumb_url=url)]     # "UXM" isn't sure by name
    monkeypatch.setattr(covermatch, "_fetch", lambda u: _jpeg(_art(1)))
    p = _covered(box / f"{HASH}.cbz", "UXM 250 (Large)", _jpeg(_art(1), quality=95))
    found = ident(cfg, p, box)
    assert found.state == "sure" and found.details["series"] == "Uncanny X-Men"


def test_inbox_cover_differs_blocks_name_sure_match(cfg, box, online, comic_db, monkeypatch):
    from test_covermatch import _art, _jpeg
    from loft import covermatch
    _, answers = online
    answers["found"] = [issue("Valiant", 477, 1966, thumb_url="https://comicvine.gamespot.com/a/v477.jpg")]
    monkeypatch.setattr(covermatch, "_fetch", lambda u: _jpeg(_art(2)))
    p = _covered(box / f"{HASH}.cbz", "Valiant 477", _jpeg(_art(1), quality=95))
    found = ident(cfg, p, box)
    assert found.state == "need" and found.reason == "Its cover doesn’t match Valiant #477"


def test_inbox_name_sure_comic_is_not_compared(cfg, box, online, comic_db, monkeypatch):
    from test_covermatch import _art, _jpeg
    from loft import covermatch
    monkeypatch.setattr(covermatch, "_fetch", lambda u: pytest.fail("no comparison for a comic sure by name"))
    p = _covered(box / f"{HASH}.cbz", "Valor 003 (EC - Aug 1955)", _jpeg(_art(1), quality=95))
    assert ident(cfg, p, box).state == "sure"


# ---------- what the cover says ----------

@pytest.fixture
def reads_covers(cfg, monkeypatch):
    from loft import covertext
    libsettings.update_library(cfg, {"cover_text": True})
    monkeypatch.setattr(covertext, "state", lambda c: {"state": "ready"})
    monkeypatch.setattr(covertext, "read", lambda c, image: [
        covertext.Box("VALIANT", 0.98, 0.1, 0.04, 0.9, 0.22), covertext.Box("28th MARCH, 1964", 0.91, 0.5, 0.89, 0.97, 0.93)])


def _pages_only(box, cover):
    p = box / f"{HASH}.cbz"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("001.jpg", cover)
        z.writestr("002.jpg", cover)
    return p


def test_inbox_comic_with_only_page_numbers_searches_its_cover_text(cfg, box, online, comic_db, reads_covers, monkeypatch):
    from test_covermatch import _art, _jpeg
    from loft import covermatch
    asked, answers = online
    answers["found"] = [issue("Valiant", 477, 1964, thumb_url="https://comicvine.gamespot.com/a/v.jpg")]
    monkeypatch.setattr(covermatch, "_fetch", lambda u: _jpeg(_art(1)))
    found = ident(cfg, _pages_only(box, _jpeg(_art(1), quality=95)), box)
    assert asked[-1]["title"] == "VALIANT" and asked[-1]["hints"].year == 1964
    assert found.state == "sure" and found.details["series_index"] == 477.0


def test_cover_text_alone_never_makes_a_match_sure(cfg, box, online, comic_db, reads_covers, monkeypatch):
    from test_covermatch import _art, _jpeg
    from loft import covermatch, autofill
    _, answers = online
    answers["found"] = [issue("Valiant", 477, 1964, thumb_url="https://comicvine.gamespot.com/a/v.jpg")]
    monkeypatch.setattr(covermatch, "_fetch", lambda u: (_ for _ in ()).throw(OSError("down")))
    monkeypatch.setattr(autofill, "comic_sure", lambda *a: True)          # even if the name rule would agree
    found = ident(cfg, _pages_only(box, _jpeg(_art(1), quality=95)), box)
    assert found.state == "need" and found.reason == "Its cover says “VALIANT · 28th MARCH, 1964”"


def test_cover_text_needs_a_closer_cover_than_a_name(cfg, box, online, comic_db, reads_covers, monkeypatch):
    from test_covermatch import _art, _jpeg
    from loft import covermatch
    _, answers = online
    answers["found"] = [issue("Valiant", 477, 1964, thumb_url="https://comicvine.gamespot.com/a/v.jpg")]
    monkeypatch.setattr(covermatch, "_fetch", lambda u: _jpeg(_art(1)))
    monkeypatch.setattr(covermatch, "distance", lambda a, b: covermatch.TEXT_MATCH + 2)   # a match by a name's rule
    found = ident(cfg, _pages_only(box, _jpeg(_art(1), quality=95)), box)
    assert found.state == "need"


def test_inbox_lists_what_the_cover_says(cfg, box, online, comic_db, reads_covers, monkeypatch):
    from test_covermatch import _art, _jpeg
    from loft import covermatch
    monkeypatch.setattr(covermatch, "_fetch", lambda u: _jpeg(_art(2)))
    p = _pages_only(box, _jpeg(_art(1), quality=95))
    row = inbox.remember(cfg, p, "cbz", state="need")
    assert ident(cfg, p, box).state == "need"          # reading the cover keeps what it said
    unread = p.with_name("other.cbz")
    unread.write_bytes(b"PK\x03\x04")
    other = inbox.remember(cfg, unread, "cbz", state="need")
    items = {i["id"]: i for i in inbox.listing(cfg, "need", 1)["items"]}
    assert items[row]["cover_text"] == "VALIANT · 28th MARCH, 1964"
    assert items[other]["cover_text"] == ""


# ---------- comics left for the owner are looked at again after an update that can do better ----------

def test_comics_waiting_for_you_are_decided_again_once_per_update_and_rar_tool(cfg, box):
    from loft.db import session
    with session(cfg.db_path) as con:
        for path, state, fmt in ((box / "Uncanny X-Men 254.cbr", "need", "cbr"), (box / "a.epub", "need", "epub"),
                                 (box / "Uncanny X-Men 255.cbz", "same", "cbz")):
            con.execute("INSERT INTO inbox(path, size, mtime, seen_at, state, fmt, reason) VALUES (?, 1, 1, 5, ?, ?, 'Named')",
                        (str(path), state, fmt))
    assert inbox.reopen_comics(cfg, tool="tar.exe") == 1
    with session(cfg.db_path) as con:
        states = dict(con.execute("SELECT fmt, state FROM inbox").fetchall())
        seen = con.execute("SELECT seen_at FROM inbox WHERE fmt = 'cbr'").fetchone()[0]
    assert states == {"cbr": "waiting", "epub": "need", "cbz": "same"} and seen == 0
    with session(cfg.db_path) as con:
        con.execute("UPDATE inbox SET state = 'need' WHERE fmt = 'cbr'")
    assert inbox.reopen_comics(cfg, tool="tar.exe") == 0
    assert inbox.reopen_comics(cfg, tool="7z.exe") == 1


# ---------- another copy of a comic already in the library, by its cover ----------

def _row_of(cfg, path):
    with session(cfg.db_path) as con:
        return dict(con.execute("SELECT * FROM inbox WHERE path = ?", (str(path),)).fetchone())


def _library_annual(cfg, box, cover: bytes) -> int:
    first = _covered(box / "first.cbz", "UXM Annual 15", cover)
    return inbox.file_one(cfg, inbox.remember(cfg, first, "cbz"),
                          details("The Uncanny X-Men Annual #15", [], series="The Uncanny X-Men Annual",
                                  series_index=15.0), locked=[])


def test_a_comic_whose_cover_matches_the_library_copy_is_set_aside_without_asking(cfg, box, online, comic_db):
    from test_covermatch import _art, _jpeg
    asked, _ = online
    bid = _library_annual(cfg, box, _jpeg(_art(1), quality=95))
    p = _covered(box / "Uncanny X-Men Annual 015.cbz", "1991 UXM Annual 15", _jpeg(_art(1), quality=70))
    inbox.run(cfg, now=T)
    inbox.run(cfg, now=T + 61)
    r = _row_of(cfg, p)
    assert r["state"] == "same" and r["same_book"] == bid
    assert asked == []          # no comic database asked: the library already has it


def test_a_different_cover_under_the_same_name_is_still_looked_up(cfg, box, online, comic_db):
    from test_covermatch import _art, _jpeg
    asked, _ = online
    _library_annual(cfg, box, _jpeg(_art(1), quality=95))
    p = _covered(box / "Uncanny X-Men Annual 015.cbz", "UXM Annual 15", _jpeg(_art(2), quality=95))
    inbox.run(cfg, now=T)
    inbox.run(cfg, now=T + 61)
    assert _row_of(cfg, p)["state"] == "need" and len(asked) == 1
