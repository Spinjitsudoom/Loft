import json

import pytest

from loft import autofill, editing, libsettings, lookups, openlibrary
from loft.db import session
from loft.titles import search_title, series_from_title


def test_titles_are_tidied_like_the_web_app_does():
    assert search_title("#04 Assassin's Creed - Revelations") == "Assassin's Creed: Revelations"
    assert search_title("Avatar_ The Last Airbender - The Sea (90)") == "Avatar: The Last Airbender: The Sea"
    assert search_title("12 - Brotherhood") == "Brotherhood"
    assert search_title("1984") == "1984"
    assert search_title("Fahrenheit 451") == "Fahrenheit 451"


def test_series_from_titles_like_the_web_app_does():
    assert series_from_title("#04 Assassin's Creed - Revelation") == ("Assassin's Creed", 4)
    assert series_from_title("Assassin's Creed Book 4") == ("Assassin's Creed", 4)
    assert series_from_title("Uprising #8") == ("Uprising", 8)
    assert series_from_title("Geronimo Stilton, Vol. 2: Cat and Mouse") == ("Geronimo Stilton", 2)
    assert series_from_title("Rumble in the Jungle (Geronimo Stilton #53)") == ("Geronimo Stilton", 53)
    for title in ("Fahrenheit 451", "Catch-22", "Assassin's Creed: Brotherhood", "1984"):
        assert series_from_title(title) is None


def c(title, authors=(), source="Google Books", **more):
    return {"source": source, "key": "", "title": title, "authors": list(authors), "published": "", "publisher": "",
            "language": "en", "isbn": "", "tags": [], "description": "", "cover_url": None, **more}


@pytest.mark.parametrize("book, cand, sure", [
    # Same title, same author (spelt another way): sure.
    (("Voices in the Dark", ["Junji Ito"]), c("Voices in the Dark", ["Junji Itou"]), True),
    (("Uzumaki", ["Ito, Junji"]), c("Uzumaki", ["Junji Ito"]), True),
    # Same title, someone else's: not this book.
    (("Uzumaki", ["Junji Ito"]), c("Uzumaki", ["Somebody Else"]), False),
    # Close enough titles (a letter apart), the author agreeing.
    (("Assassin's Creed: Revelation", ["Oliver Bowden"]), c("Assassin's Creed: Revelations", ["Oliver Bowden"]), True),
    # Different books.
    (("Brotherhood", ["Oliver Bowden"]), c("Renaissance", ["Oliver Bowden"]), False),
    (("Assassin's Creed: Brotherhood", ["Oliver Bowden"]), c("Assassin's Creed: Unity", ["Oliver Bowden"]), False),
    (("Assassin's Creed: The Fall #1", ["Karl Kerschl"]), c("Assassin's Creed: The Fall #2", ["Karl Kerschl"]), False),
    # The series said another way round.
    (("Geronimo Stilton #53: Rumble in the Jungle", ["Geronimo Stilton"]),
     c("Rumble in the Jungle (Geronimo Stilton #53)", ["Geronimo Stilton"]), True),
    (("Mighty Mount Kilimanjaro", ["Geronimo Stilton"]), c("Mighty Mount Kilimanjaro #41", ["Geronimo Stilton"]), True),
    # No author known: the whole title has to match, by someone.
    (("The Left Hand of Darkness", []), c("The Left Hand of Darkness", ["Ursula K. Le Guin"]), True),
    (("The Left Hand of Darkness", []), c("The Left Hand of Darkness", []), False),
    # ...a part title alone only when the match says it's in that series.
    (("#04 Assassin's Creed - Revelation", []), c("Revelations", ["Oliver Bowden"]), False),
    (("#04 Assassin's Creed - Revelation", []),
     c("Revelations", ["Oliver Bowden"], description="Assassin's Creed: Revelations is the novelisation…"), True),
])
def test_only_a_sure_match_is_used(book, cand, sure):
    title, authors = book
    assert autofill.is_sure(title, authors, cand) is sure


@pytest.fixture
def online(monkeypatch, cfg):
    """lookups.search answers from `answers` (a list of matches, or an exception); covers are tiny JPEGs."""
    from conftest import png
    asked = []
    answers = {"found": []}

    def search(c, **q):
        asked.append(q)
        if q.get("failed") is not None:
            q["failed"].extend(answers.get("failed", []))
        value = answers["found"]
        if isinstance(value, Exception):
            raise value
        return [dict(x) for x in value]

    monkeypatch.setattr(lookups, "search", search)
    monkeypatch.setattr(openlibrary, "fetch_cover", lambda c, url: png((200, 30, 30), (60, 90)))
    autofill._enqueue(cfg)  # the library starts empty: nothing put aside
    return asked, answers


def book(cfg, book_id):
    with session(cfg.db_path) as con:
        return dict(con.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone())


def state(cfg, book_id):
    with session(cfg.db_path) as con:
        return con.execute("SELECT state FROM autofill WHERE book_id = ?", (book_id,)).fetchone()["state"]


MATCH = c("Uzumaki", ["Junji Ito"], tags=["Horror", "Manga"], description="A town haunted by spirals.",
          publisher="VIZ", published="2013", cover_url="https://covers.openlibrary.org/b/id/1-L.jpg")


def test_a_new_book_is_filled_in_from_a_sure_match(cfg, add, online):
    asked, answers = online
    answers["found"] = [c("Uzumaki", ["Someone Else"], description="Not it."), MATCH]
    bid = add("Uzumaki", authors=["Junji Ito"])
    assert autofill.run(cfg, pause=0) == 1
    b = book(cfg, bid)
    assert b["description"] == "A town haunted by spirals." and json.loads(b["tags"]) == ["Horror", "Manga"]
    assert b["publisher"] == "VIZ" and b["published"] == "2013" and b["has_cover"] == 1
    # Filled in like the admin had: scans of a changed file leave it.
    assert {"description", "tags", "publisher", "cover"} <= set(json.loads(b["locked"]))
    assert asked[0]["title"] == "Uzumaki" and asked[0]["author"] == "Junji Ito"
    assert state(cfg, bid) == "filled"
    # Admins hear about it.
    with session(cfg.db_path) as con:
        assert con.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0  # no one to tell yet: fine
    over = autofill.overview(cfg)
    assert over["filled"][0]["book"]["id"] == bid and over["filled"][0]["sources"] == ["Google Books"]
    assert set(over["filled"][0]["fields"]) == {"description", "tags", "publisher", "published", "language", "cover"}


def test_nothing_already_there_changes(cfg, add, online):
    _, answers = online
    answers["found"] = [MATCH]
    bid = add("Uzumaki", authors=["Junji Ito"], tags=["Mine"], description="My words.")
    editing.edit_book(cfg, bid, {"publisher": ""})  # the admin cleared it on purpose
    autofill.run(cfg, pause=0)
    b = book(cfg, bid)
    assert b["description"] == "My words." and json.loads(b["tags"]) == ["Mine"] and b["publisher"] == ""


def test_without_a_sure_match_nothing_changes(cfg, add, online):
    _, answers = online
    answers["found"] = [c("Uzumaki", ["Someone Else"], description="Not it.")]
    bid = add("Uzumaki", authors=["Junji Ito"])
    assert autofill.run(cfg, pause=0) == 0
    assert book(cfg, bid)["description"] == "" and state(cfg, bid) == "unsure"
    assert [b["id"] for b in autofill.overview(cfg)["unsure"]] == [bid]


def test_a_file_name_title_gets_the_real_one_and_its_series(cfg, add, online):
    _, answers = online
    answers["found"] = [c("Revelations", ["Oliver Bowden"],
                          description="Assassin's Creed: Revelations is the novelisation of the game.")]
    bid = add("#04 Assassin's Creed - Revelation", authors=[])
    with session(cfg.db_path) as con:
        con.execute("UPDATE books SET title_from_name = 1 WHERE id = ?", (bid,))
    autofill.run(cfg, pause=0)
    b = book(cfg, bid)
    assert b["title"] == "Revelations" and json.loads(b["authors"]) == ["Oliver Bowden"]
    assert b["series"] == "Assassin's Creed" and b["series_index"] == 4


def test_a_number_on_the_match_alone_isnt_a_series(cfg, add, online):
    _, answers = online
    answers["found"] = [c("Mighty Mount Kilimanjaro #41", ["Geronimo Stilton"], description="Up we go.")]
    bid = add("Mighty Mount Kilimanjaro", authors=["Geronimo Stilton"])
    autofill.run(cfg, pause=0)
    b = book(cfg, bid)
    assert b["description"] == "Up we go." and b["series"] == ""
    answers["found"] = [c("Rumble in the Jungle (Geronimo Stilton #53)", ["Geronimo Stilton"], description="Roar.")]
    bid = add("Rumble in the Jungle", authors=["Geronimo Stilton"])
    autofill.run(cfg, pause=0)
    b = book(cfg, bid)
    assert b["series"] == "Geronimo Stilton" and b["series_index"] == 53


def test_books_already_there_wait_for_the_admin(cfg, add, monkeypatch):
    monkeypatch.setattr(lookups, "search", lambda c, **q: [dict(MATCH)])
    monkeypatch.setattr(openlibrary, "fetch_cover", lambda c, url: b"")
    old = add("Uzumaki", authors=["Junji Ito"])
    assert autofill.run(cfg, pause=0) == 0          # the first run puts them aside
    assert state(cfg, old) == "before" and autofill.overview(cfg)["before"] == 1
    new = add("Uzumaki", authors=["Junji Ito"])
    assert autofill.run(cfg, pause=0) == 1 and state(cfg, new) == "filled"
    assert autofill.look_up_the_rest(cfg) == 1
    assert autofill.run(cfg, pause=0) == 1 and state(cfg, old) == "filled"


def test_switched_off_nothing_is_looked_up(cfg, add, online):
    asked, _ = online
    add("Uzumaki", authors=["Junji Ito"])
    libsettings.update_library(cfg, {"auto_lookup": False})
    assert autofill.run(cfg, pause=0) == 0 and asked == []
    libsettings.update_library(cfg, {"auto_lookup": True, "online_lookups": False})
    assert autofill.run(cfg, pause=0) == 0 and asked == []


def test_a_service_down_is_tried_again_on_later_scans(cfg, add, online):
    _, answers = online
    answers["found"] = openlibrary.LookupFailed("down")
    bid = add("Uzumaki", authors=["Junji Ito"])
    autofill.run(cfg, pause=0)
    assert state(cfg, bid) == "waiting"           # stays queued...
    autofill.run(cfg, pause=0)
    autofill.run(cfg, pause=0)
    assert state(cfg, bid) == "unsure"            # ...three times at most


def test_a_book_with_everything_isnt_looked_up(cfg, add, online, make_pdf):
    asked, _ = online
    bid = add("Full", tags=["x"], description="d")
    with session(cfg.db_path) as con:
        con.execute("UPDATE books SET has_cover = 1 WHERE id = ?", (bid,))
    autofill.run(cfg, pause=0)
    assert asked == [] and state(cfg, bid) == "complete"


def test_undo_puts_the_book_back(cfg, add, online):
    _, answers = online
    answers["found"] = [MATCH]
    bid = add("Uzumaki", authors=["Junji Ito"])
    autofill.run(cfg, pause=0)
    editing.edit_book(cfg, bid, {"publisher": "Kept"})   # changed since: stays
    autofill.undo(cfg, bid)
    b = book(cfg, bid)
    assert b["description"] == "" and json.loads(b["tags"]) == [] and b["has_cover"] == 0
    assert b["publisher"] == "Kept"
    assert json.loads(b["locked"]) == ["publisher"]
    assert state(cfg, bid) == "undone"
    autofill.run(cfg, pause=0)
    assert book(cfg, bid)["description"] == ""          # not looked up by itself again
    with pytest.raises(LookupError):
        autofill.undo(cfg, bid)


def test_admins_are_told_and_can_undo_from_the_app(client, cfg, online):
    _, answers = online
    answers["found"] = [c("Tide Line", ["Someone"], description="Waves.")]
    r = client.get("/api/library")
    assert r.json()["auto_lookup"] is True
    with session(cfg.db_path) as con:
        bid = con.execute("SELECT id FROM books WHERE title = 'Tide Line'").fetchone()["id"]
        con.execute("UPDATE autofill SET state = 'waiting'")  # as if just added
        con.execute("UPDATE books SET authors = '[]' WHERE id = ?", (bid,))
    autofill.run(cfg, pause=0)
    note = client.get("/api/notifications").json()["items"][0]
    assert note["link"] == "#/filled" and "Filled in details for" in note["text"]
    over = client.get("/api/autofill").json()
    assert bid in [f["book"]["id"] for f in over["filled"]]
    assert client.post(f"/api/autofill/{bid}/undo").status_code == 200
    assert client.post(f"/api/autofill/{bid}/undo").status_code == 404
    r = client.post("/api/autofill/rest")
    assert r.status_code == 202 and "queued" in r.json()


def test_undoing_a_filled_cover_clears_it(cfg, add, online):
    _, answers = online
    answers["found"] = [MATCH]
    bid = add("Uzumaki", authors=["Junji Ito"])
    autofill.run(cfg, pause=0)
    assert book(cfg, bid)["has_cover"] == 1
    autofill.undo(cfg, bid)
    b = book(cfg, bid)
    assert b["has_cover"] == 0 and b["cover_color"] is None


# ---------- comics: Comic Vine and Metron ----------

def _make_comic(cfg, bid):
    with session(cfg.db_path) as con:
        con.execute("UPDATE book_files SET format = 'cbz', path = ? WHERE book_id = ?", (f"/b/{bid}.cbz", bid))


def test_first_comic_source_requeues_unsure_comics(cfg, add, monkeypatch):
    from loft import comicvine, libsettings, metron
    monkeypatch.setattr(comicvine, "check_key", lambda v: None)
    monkeypatch.setattr(metron, "check_account", lambda u, p: None)
    comic, novel = add("Pinocchio"), add("Uzumaki")
    _make_comic(cfg, comic)
    with session(cfg.db_path) as con:
        con.execute("INSERT INTO autofill(book_id, state, tries) VALUES (?, 'unsure', 3), (?, 'unsure', 3)", (comic, novel))
    libsettings.update_library(cfg, {"comicvine_key": "0123456789abcdef0123456789abcdef01234567"})
    with session(cfg.db_path) as con:
        rows = {r["book_id"]: (r["state"], r["tries"]) for r in con.execute("SELECT * FROM autofill")}
    assert rows[comic] == ("waiting", 0) and rows[novel] == ("unsure", 3)
    with session(cfg.db_path) as con:
        con.execute("UPDATE autofill SET state = 'unsure' WHERE book_id = ?", (comic,))
    libsettings.update_library(cfg, {"metron_user": "reader", "metron_password": "s3cret-pass"})
    assert state(cfg, comic) == "waiting"  # a newly saved key or account asks again: it may be a fixed one
    with session(cfg.db_path) as con:
        con.execute("UPDATE autofill SET state = 'unsure' WHERE book_id = ?", (comic,))
    libsettings.update_library(cfg, {"comicvine_key": ""})
    assert state(cfg, comic) == "unsure"  # removing a key doesn't


PINOCCHIO_FILE = "The Wonderful Adventures of Pinocchio -- Four Color, Volume 2, 1962 mar -- Dell.cbz"


def cv(title, series, number, year, publisher="Dell", source="Comic Vine", **more):
    return {"key": "", "source": source, "title": title, "authors": ["Chase Craig"], "series": series,
            "series_index": float(number), "published": f"{year}-03", "publisher": publisher, "language": "",
            "isbn": "", "tags": [], "description": "Adapted from the film.", "cover_url": None, "cover_year": year,
            "link": f"https://comicvine.gamespot.com/issue/4000-{number}/", **more}


@pytest.fixture
def comic_db(monkeypatch):
    from loft import comicvine, metron
    monkeypatch.setattr(comicvine, "key", lambda cfg: "k")
    monkeypatch.setattr(metron, "key", lambda cfg: ("", ""))
    comicvine._limited_until = 0.0
    metron._limited_until = 0.0
    yield
    comicvine._limited_until = 0.0


def comic_book(cfg, add, title, file_name=None, **values):
    import zipfile
    bid = add(title, authors=["Walt Disney"])
    path = cfg.books_dirs[0] / (file_name or f"{bid}.cbz")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("page1.png", b"x")
    with session(cfg.db_path) as con:
        con.execute("UPDATE book_files SET format = 'cbz', path = ? WHERE book_id = ?", (str(path), bid))
        if values:
            con.execute(f"UPDATE books SET {', '.join(f'{k} = ?' for k in values)} WHERE id = ?", (*values.values(), bid))
    autofill._enqueue(cfg)
    return bid


def test_comic_sure_rule():
    from loft.comicmeta import Hints
    match = cv("Walt Disney's The Wonderful Adventures of Pinocchio", "Four Color", 1203, 1962)
    title = "The Wonderful Adventures of Pinocchio"
    assert autofill.comic_sure(title, Hints(year=1962, publisher="Dell"), match)
    assert not autofill.comic_sure(title, Hints(), match)                      # nothing else agrees
    assert not autofill.comic_sure(title, Hints(year=1971), match)             # the year disagrees
    assert not autofill.comic_sure(title, Hints(year=1962, publisher="Gold Key"), match)
    assert not autofill.comic_sure("Uzumaki", Hints(year=1962), match)        # another title


def test_pinocchio_fills_from_comic_vine(cfg, add, online, comic_db):
    _, answers = online
    answers["found"] = [cv("Walt Disney's Pinocchio", "Four Color", 92, 1945),
                        cv("Walt Disney's The Wonderful Adventures of Pinocchio", "Four Color", 1203, 1962)]
    bid = comic_book(cfg, add, "The Wonderful Adventures of Pinocchio", PINOCCHIO_FILE, published="1939")
    assert autofill.fill_book(cfg, bid) == "filled"
    b = book(cfg, bid)
    assert (b["series"], b["series_index"], b["publisher"], b["published"]) == ("Four Color", 1203.0, "Dell", "1939")
    assert b["details_source"] == "Comic Vine" and b["details_link"].startswith("https://comicvine.gamespot.com/")


def test_common_title_without_hints_stays_unsure(cfg, add, online, comic_db):
    _, answers = online
    answers["found"] = [cv("Batman", "Batman", 1, 1940, publisher="DC"), cv("Batman", "Batman", 1, 2016, publisher="DC")]
    bid = comic_book(cfg, add, "Batman")
    assert autofill.fill_book(cfg, bid) == "unsure"


def test_disagreeing_year_is_not_sure(cfg, add, online, comic_db):
    _, answers = online
    answers["found"] = [cv("The Wonderful Adventures of Pinocchio", "Four Color", 1203, 1971)]
    bid = comic_book(cfg, add, "The Wonderful Adventures of Pinocchio", PINOCCHIO_FILE)
    assert autofill.fill_book(cfg, bid) == "unsure"


def test_book_sources_dont_fill_comics_once_a_comic_source_is_set(cfg, add, online, comic_db):
    _, answers = online
    answers["found"] = [c("The Wonderful Adventures of Pinocchio", ["Carlo Collodi"], source="Open Library",
                          description="The novel.", published="1883")]
    bid = comic_book(cfg, add, "The Wonderful Adventures of Pinocchio", PINOCCHIO_FILE)
    assert autofill.fill_book(cfg, bid) == "unsure"
    assert book(cfg, bid)["description"] == ""


def test_without_comic_sources_comics_keep_todays_rule(cfg, add, online):
    _, answers = online
    answers["found"] = [c("Uzumaki", ["Walt Disney"], source="Open Library", description="Spirals.")]
    bid = comic_book(cfg, add, "Uzumaki")
    assert autofill.fill_book(cfg, bid) == "filled"
    assert book(cfg, bid)["description"] == "Spirals."


def test_limited_source_leaves_comics_waiting(cfg, add, online, comic_db, monkeypatch):
    import time as _time
    from loft import comicvine
    first, second = comic_book(cfg, add, "Saga"), comic_book(cfg, add, "Paper Girls")
    novel = add("Uzumaki", authors=["Junji Ito"])
    asked = []

    def search(c, **q):
        asked.append(q["title"])
        if q.get("comic"):
            comicvine._limited_until = _time.time() + 3600
            raise comicvine.Limited("limited")
        return [dict(MATCH)]

    monkeypatch.setattr(lookups, "search", search)
    autofill._enqueue(cfg)
    autofill.run(cfg, pause=0)
    with session(cfg.db_path) as con:
        rows = {r["book_id"]: (r["state"], r["tries"]) for r in con.execute("SELECT * FROM autofill")}
    assert rows[first] == ("waiting", 0) and rows[second] == ("waiting", 0)
    assert rows[novel][0] == "filled"
    assert asked.count("Paper Girls") == 0


def test_undo_clears_the_credit(cfg, add, online, comic_db):
    _, answers = online
    answers["found"] = [cv("The Wonderful Adventures of Pinocchio", "Four Color", 1203, 1962)]
    bid = comic_book(cfg, add, "The Wonderful Adventures of Pinocchio", PINOCCHIO_FILE)
    autofill.fill_book(cfg, bid)
    autofill.undo(cfg, bid)
    b = book(cfg, bid)
    assert (b["details_source"], b["details_link"], b["series"]) == ("", "", "")


def test_failing_comic_source_uses_a_try_not_unsure(cfg, add, online, comic_db):
    _, answers = online
    answers["found"] = [c("The Wonderful Adventures of Pinocchio", ["Carlo Collodi"], source="Open Library")]
    answers["failed"] = ["Comic Vine"]
    bid = comic_book(cfg, add, "The Wonderful Adventures of Pinocchio", PINOCCHIO_FILE)
    assert autofill.fill_book(cfg, bid) == "waiting"
    with session(cfg.db_path) as con:
        assert con.execute("SELECT tries FROM autofill WHERE book_id = ?", (bid,)).fetchone()["tries"] == 1


def test_numbered_titles_past_nine_can_be_sure():
    from loft.comicmeta import Hints
    issue = cv("Chapter Twelve", "Saga", 12, 2013, publisher="Image")
    assert autofill.comic_sure("Saga #12", Hints("Saga", "12", 2013), issue)
    assert autofill.comic_sure("Saga 012", Hints("Saga", "12", 2013), issue)
    assert not autofill.comic_sure("Saga #13", Hints("Saga", "13", 2013), issue)


def test_a_title_that_is_only_the_series_needs_the_number_or_month():
    from loft.comicmeta import Hints
    issue = cv("Batman", "Batman", 445, 1990, publisher="DC Comics", published="1990-03")
    assert not autofill.comic_sure("Batman", Hints("Batman", "", 1990, None, "DC Comics"), issue)
    assert autofill.comic_sure("Batman", Hints("Batman", "445", 1990, None, "DC Comics"), issue)
    assert autofill.comic_sure("Batman", Hints("Batman", "", 1990, 3, "DC Comics"), issue)
    assert not autofill.comic_sure("Batman", Hints("Batman", "", 1990, 1, "DC Comics"), issue)


def test_comics_wait_while_the_inbox_uses_the_databases(cfg, add, online, comic_db, monkeypatch):
    from loft import inbox
    bid = comic_book(cfg, add, "Saga")
    monkeypatch.setattr(inbox, "comics_waiting", lambda c: True)
    asked, _ = online
    assert autofill.fill_book(cfg, bid) == "waiting"
    assert asked == []


def _covered_comic(cfg, add, title, cover: bytes):
    import zipfile
    bid = comic_book(cfg, add, title)
    with session(cfg.db_path) as con:
        path = con.execute("SELECT path FROM book_files WHERE book_id = ?", (bid,)).fetchone()["path"]
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("001.jpg", cover)
        z.writestr("002.jpg", cover)
    return bid


def test_autofill_comic_uses_the_cover(cfg, add, online, comic_db, monkeypatch):
    from test_covermatch import _art, _jpeg
    from loft import covermatch
    _, answers = online
    pics = {"https://comicvine.gamespot.com/a/1.jpg": _jpeg(_art(1)), "https://comicvine.gamespot.com/a/2.jpg": _jpeg(_art(2))}
    monkeypatch.setattr(covermatch, "_fetch", lambda u: pics[u])
    answers["found"] = [cv("Batman", "Batman", 1, 1940, publisher="DC", thumb_url="https://comicvine.gamespot.com/a/2.jpg"),
                        cv("Batman", "Batman", 1, 2016, publisher="DC", thumb_url="https://comicvine.gamespot.com/a/1.jpg")]
    bid = _covered_comic(cfg, add, "Batman", _jpeg(_art(1), quality=95))
    assert autofill.fill_book(cfg, bid) == "filled"          # not sure by name; the 2016 cover matches
    assert book(cfg, bid)["series_index"] == 1.0


def test_autofill_comic_whose_cover_differs_stays_unsure(cfg, add, online, comic_db, monkeypatch):
    from test_covermatch import _art, _jpeg
    from loft import covermatch
    _, answers = online
    monkeypatch.setattr(covermatch, "_fetch", lambda u: _jpeg(_art(2)))
    answers["found"] = [cv("Walt Disney's The Wonderful Adventures of Pinocchio", "Four Color", 1203, 1962,
                           thumb_url="https://comicvine.gamespot.com/a/1203.jpg")]
    bid = comic_book(cfg, add, "The Wonderful Adventures of Pinocchio", PINOCCHIO_FILE, published="1939")
    import zipfile
    with session(cfg.db_path) as con:
        path = con.execute("SELECT path FROM book_files WHERE book_id = ?", (bid,)).fetchone()["path"]
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("001.jpg", _jpeg(_art(1), quality=95))
    assert autofill.fill_book(cfg, bid) == "unsure"


def test_autofill_hash_titled_comic_uses_cover_text(cfg, add, online, comic_db, monkeypatch):
    from test_covermatch import _art, _jpeg
    from loft import covermatch, covertext, libsettings
    asked, answers = online
    libsettings.update_library(cfg, {"cover_text": True})
    monkeypatch.setattr(covertext, "state", lambda c: {"state": "ready"})
    monkeypatch.setattr(covertext, "read", lambda c, image: [covertext.Box("VALIANT", 0.98, 0.1, 0.04, 0.9, 0.22)])
    answers["found"] = [cv("Valiant #477", "Valiant", 477, 1966, publisher="IPC", thumb_url="https://comicvine.gamespot.com/a/v.jpg")]
    monkeypatch.setattr(covermatch, "_fetch", lambda u: _jpeg(_art(1)))
    bid = _covered_comic(cfg, add, "9232114fcf5d3f3465bc97ca214596f0", _jpeg(_art(1), quality=95))
    assert autofill.fill_book(cfg, bid) == "filled"
    assert asked[-1]["title"] == "VALIANT"
    answers["found"] = [cv("Valiant #478", "Valiant", 478, 1966, publisher="IPC", thumb_url="https://comicvine.gamespot.com/a/w.jpg")]
    monkeypatch.setattr(covermatch, "_fetch", lambda u: _jpeg(_art(2)))
    bid2 = _covered_comic(cfg, add, "1232114fcf5d3f3465bc97ca214596f0", _jpeg(_art(1), quality=95))
    assert autofill.fill_book(cfg, bid2) == "unsure"          # the text found it, but the cover doesn't match
    answers["found"] = [cv("Valiant #479", "Valiant", 479, 1966, publisher="IPC", thumb_url="https://comicvine.gamespot.com/a/x.jpg")]
    monkeypatch.setattr(covermatch, "_fetch", lambda u: _jpeg(_art(1)))
    monkeypatch.setattr(covermatch, "distance", lambda a, b: covermatch.TEXT_MATCH + 2)
    bid3 = _covered_comic(cfg, add, "3232114fcf5d3f3465bc97ca214596f0", _jpeg(_art(1), quality=95))
    assert autofill.fill_book(cfg, bid3) == "unsure"          # close, but not close enough for text alone
