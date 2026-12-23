"""From your shelves today: one book a day you haven't started, from your own shelves first."""

import pytest

from loft import auth, library, picks, reading, shelves
from loft.db import session


@pytest.fixture
def etta(cfg):
    return auth.create_user(cfg, "Etta", "longpassword")


def _file(cfg, book_id):
    with session(cfg.db_path) as con:
        return con.execute("SELECT id FROM book_files WHERE book_id = ?", (book_id,)).fetchone()["id"]


def daily(cfg, uid, today="2026-12-23"):
    with session(cfg.db_path) as con:
        return picks.daily(con, uid, today)


def finish(cfg, uid, bid):
    reading.save_progress(cfg, uid, bid, file_id=_file(cfg, bid), page=9, pages=10)


def test_shelf_books_come_first(cfg, etta, add):
    want, mine, other = add("Want"), add("Mine"), add("Other")
    want_shelf = shelves.list_shelves(cfg, etta.id)[0]["id"]
    comfort = shelves.create(cfg, etta.id, "Comfort")["id"]
    shelves.add(cfg, etta.id, want_shelf, want)
    shelves.add(cfg, etta.id, comfort, mine)
    got = daily(cfg, etta.id)
    assert {(p["id"], p["why"]) for p in got[:2]} == {(want, "On your Want to read shelf"),
                                                      (mine, "On your shelf Comfort")}
    assert (got[2]["id"], got[2]["why"]) == (other, "You haven't started this one yet")


def test_next_in_a_series_you_finished(cfg, etta, add):
    one, two, three = (add(f"S{i}", series="S", index=i) for i in (1, 2, 3))
    finish(cfg, etta.id, one)
    nexts = [p for p in daily(cfg, etta.id) if p["why"].startswith("Next in")]
    assert [(p["id"], p["why"]) for p in nexts] == [(two, "Next in S, which you've been reading")]
    assert three in [p["id"] for p in daily(cfg, etta.id)]   # still pickable, as an unstarted book


def test_started_and_finished_books_are_never_picked(cfg, etta, add):
    started, done, fresh = add("Started"), add("Done"), add("Fresh")
    reading.save_progress(cfg, etta.id, started, file_id=_file(cfg, started), page=2, pages=10)
    finish(cfg, etta.id, done)
    assert [p["id"] for p in daily(cfg, etta.id)] == [fresh]


def test_same_pick_all_day_and_different_tomorrow(cfg, etta, add):
    for i in range(30):
        add(f"Book {i}")
    assert daily(cfg, etta.id) == daily(cfg, etta.id)
    firsts = {daily(cfg, etta.id, f"2026-12-{d:02}")[0]["id"] for d in range(1, 11)}
    assert len(firsts) > 1
    assert len(daily(cfg, etta.id)) == 12


def test_nothing_to_pick(cfg, etta, add):
    only = add("Only")
    finish(cfg, etta.id, only)
    assert daily(cfg, etta.id) == []
    assert "pick" not in [r["kind"] for r in library.home(cfg, etta)["rows"]]


def test_the_pick_is_a_home_row(cfg, etta, add):
    add("Fresh")
    row = next(r for r in library.home(cfg, etta)["rows"] if r["kind"] == "pick")
    assert row["title"] == "From your shelves today" and row["picks"][0]["title"] == "Fresh"


def test_the_pick_holds_all_day_while_the_library_changes(cfg, etta, add):
    """Review: a book added, another book started or shelved mustn't reshuffle today's pick."""
    ids = [add(f"Book {i}") for i in range(30)]
    for day in range(1, 11):
        today = f"2026-11-{day:02}"
        first = daily(cfg, etta.id, today)[0]["id"]
        new = add(f"New on {today}")
        assert daily(cfg, etta.id, today)[0]["id"] in (first, new), today   # only a new book can outrank it
        other = next(b for b in ids if b != first)
        reading.save_progress(cfg, etta.id, other, file_id=_file(cfg, other), page=1, pages=10)
        ids.remove(other)
        assert daily(cfg, etta.id, today)[0]["id"] in (first, new), today
    before = [p["id"] for p in daily(cfg, etta.id)]
    shelved = before[3]
    shelves.add(cfg, etta.id, shelves.create(cfg, etta.id, "Later")["id"], shelved)
    after = [p["id"] for p in daily(cfg, etta.id) if p["id"] != shelved]
    assert after[:5] == [b for b in before if b != shelved][:5]   # the rest of the library keeps its order
