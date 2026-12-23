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
