"""The admin Overview: reading and listening time recorded from place saves, and the library's figures."""

import time

import pytest

from loft import auth, reading
from loft.db import session
from test_audiobooks import add_audiobook

T = 1_790_000_000   # September 2026: in the past, so the clock-ahead cap leaves it alone


@pytest.fixture
def people(cfg):
    return auth.create_user(cfg, "Etta", "longpassword", admin=True), auth.create_user(cfg, "Sam", "longpassword")


def _file(cfg, book_id):
    with session(cfg.db_path) as con:
        return con.execute("SELECT id FROM book_files WHERE book_id = ?", (book_id,)).fetchone()["id"]


def day(at):
    return time.strftime("%Y-%m-%d", time.localtime(at))


def seconds(cfg, uid):
    with session(cfg.db_path) as con:
        return {(r["day"], r["kind"]): r["seconds"] for r in con.execute(
            "SELECT * FROM reading_time WHERE user_id = ?", (uid,))}


def test_reading_time_is_the_gap_between_saves(cfg, people, add):
    etta, _ = people
    b = add("Book")
    f = _file(cfg, b)
    reading.save_progress(cfg, etta.id, b, file_id=f, page=1, pages=50, at=T)
    reading.save_progress(cfg, etta.id, b, file_id=f, page=2, pages=50, at=T + 90)
    reading.save_progress(cfg, etta.id, b, file_id=f, page=3, pages=50, at=T + 90 + 3600)  # left open: capped
    assert seconds(cfg, etta.id) == {(day(T), "reading"): 90 + 300}


def test_first_save_and_older_saves_add_nothing(cfg, people, add):
    etta, _ = people
    b = add("Book")
    f = _file(cfg, b)
    reading.save_progress(cfg, etta.id, b, file_id=f, page=5, pages=50, at=T)
    reading.save_progress(cfg, etta.id, b, file_id=f, page=4, pages=50, at=T - 60)   # late, older
    assert seconds(cfg, etta.id) == {}


def test_listening_is_capped_at_a_minute(cfg, people):
    etta, _ = people
    ab = add_audiobook(cfg)
    reading.save_listening(cfg, etta.id, ab, track=0, seconds=10, at=T)
    reading.save_listening(cfg, etta.id, ab, track=0, seconds=25, at=T + 15)
    reading.save_listening(cfg, etta.id, ab, track=0, seconds=30, at=T + 15 + 1800)  # paused half an hour
    assert seconds(cfg, etta.id) == {(day(T), "listening"): 15 + 60}


def test_offline_saves_count_on_their_own_days(cfg, people, add):
    etta, _ = people
    b = add("Book")
    f = _file(cfg, b)
    for i, at in enumerate((T, T + 100, T + 86400, T + 86400 + 50)):
        reading.save_progress(cfg, etta.id, b, file_id=f, page=i, pages=50, at=at)
    # the day-long gap counts as a book left open (the cap): the server cannot tell it from a new session
    assert seconds(cfg, etta.id) == {(day(T), "reading"): 100, (day(T + 86400), "reading"): 300 + 50}


# ---------- the figures ----------

from loft import overview  # noqa: E402


def _seed(cfg, uid, at, kind, secs):
    with session(cfg.db_path) as con:
        con.execute("INSERT INTO reading_time(user_id, day, kind, seconds) VALUES (?, ?, ?, ?)",
                    (uid, day(at), kind, secs))


def test_figures_count_the_library(cfg, people, add):
    etta, _ = people
    add("One", authors=["A"], series="S", index=1)
    add("Two", authors=["A", "B"], series="S", index=2)
    add("Three", authors=["C"])
    add_audiobook(cfg, "Unheard")                      # kept, but nobody has started it
    started = add_audiobook(cfg, "Heard")
    reading.save_listening(cfg, etta.id, started, track=0, seconds=5)
    f = overview.figures(cfg)
    assert (f["books"], f["authors"], f["series"], f["people"]) == (4, 4, 1, 2)   # A, B, C, Burnett
    assert f["disk_bytes"] == 30                       # the fixture's files are 10 bytes; audiobooks have none


def test_days_are_fourteen_ending_today(cfg, people):
    etta, _ = people
    now = time.time()
    _seed(cfg, etta.id, now, "reading", 60)
    _seed(cfg, etta.id, now - 13 * 86400, "listening", 120)
    _seed(cfg, etta.id, now - 14 * 86400, "reading", 600)
    f = overview.figures(cfg, now=now)
    days = f["days"]
    assert len(days) == 14 and days[-1] == {"day": day(now), "reading": 60, "listening": 0}
    assert days[0] == {"day": day(now - 13 * 86400), "reading": 0, "listening": 120}
    assert f["total"] == {"reading": 660, "listening": 120}


def test_week_and_now(cfg, people, add):
    etta, sam = people
    now = time.time()
    _seed(cfg, etta.id, now - 86400, "reading", 100)
    _seed(cfg, sam.id, now - 6 * 86400, "listening", 50)
    _seed(cfg, sam.id, now - 8 * 86400, "reading", 999)
    f = overview.figures(cfg, now=now)
    assert f["week"] == {"reading": 100, "listening": 50, "people": 2}
    b, c = add("B"), add("C")
    reading.save_progress(cfg, etta.id, b, file_id=_file(cfg, b), page=1, pages=9, at=now - 30)
    reading.save_progress(cfg, sam.id, c, file_id=_file(cfg, c), page=1, pages=9, at=now - 700)
    f = overview.figures(cfg, now=now)
    assert f["reading_now"] == 1 and f["checked_out"] == 2


def test_empty_server(cfg):
    f = overview.figures(cfg)
    assert (f["books"], f["authors"], f["series"], f["people"], f["disk_bytes"], f["checked_out"],
            f["reading_now"]) == (0,) * 7
    assert f["total"] == {"reading": 0, "listening": 0} and f["week"] == {"reading": 0, "listening": 0, "people": 0}
    assert len(f["days"]) == 14 and all(d["reading"] == d["listening"] == 0 for d in f["days"])


def test_overview_is_for_admins(client, cfg):
    r = client.get("/api/overview")
    assert r.status_code == 200 and len(r.json()["days"]) == 14
    auth.create_user(cfg, "Sam", "longpassword")
    assert client.post("/api/login", json={"username": "Sam", "password": "longpassword"}).status_code == 200
    assert client.get("/api/overview").status_code == 403
