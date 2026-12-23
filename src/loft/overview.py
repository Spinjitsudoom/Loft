"""The admin Overview: how much people read and listen, recorded from the place saves Loft already
gets, and the library's figures."""

from __future__ import annotations

import datetime
import time

READ_CAP = 300     # seconds; a book left open all afternoon counts 5 minutes
LISTEN_CAP = 60    # the player saves every 15 s while playing, so a long pause counts a minute


def day_of(at: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(at))


def record(con, user_id: int, prev_at: float | None, at: float, listening: bool) -> None:
    """Add the time since this person's previous save of the same book, capped, to the day of this save.
    The first save of a session, and a save no newer than the kept one, add nothing."""
    if prev_at is None or at <= prev_at:
        return
    gap = min(at - prev_at, LISTEN_CAP if listening else READ_CAP)
    con.execute(
        "INSERT INTO reading_time(user_id, day, kind, seconds) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(user_id, day, kind) DO UPDATE SET seconds = seconds + excluded.seconds",
        (user_id, day_of(at), "listening" if listening else "reading", gap))


DAYS = 14          # the bars
WEEK = 7           # the sentence
NOW_WINDOW = 600   # a place saved this recently: reading right now


def figures(cfg, now: float | None = None) -> dict:
    """What an admin sees at the top of Library settings: the library's size, and the last two weeks of
    reading and listening."""
    from .db import session

    now = time.time() if now is None else now
    today = datetime.date.fromtimestamp(now)
    days = [(today - datetime.timedelta(days=n)).isoformat() for n in range(DAYS - 1, -1, -1)]
    # The library's books, and the LibriVox recordings somebody has started (the rest are nobody's yet).
    counted = "(books.source = '' OR books.id IN (SELECT book_id FROM progress))"
    with session(cfg.db_path) as con:
        one = lambda sql, args=(): con.execute(sql, args).fetchone()[0] or 0  # noqa: E731
        out = {
            "books": one(f"SELECT COUNT(*) FROM books WHERE {counted}"),
            "authors": one(f"SELECT COUNT(DISTINCT j.value) FROM books, json_each(books.authors) j WHERE {counted}"),
            "series": one(f"SELECT COUNT(DISTINCT series) FROM books WHERE series != '' AND {counted}"),
            "people": one("SELECT COUNT(*) FROM users"),
            "disk_bytes": one("SELECT SUM(f.size) FROM book_files f JOIN books ON books.id = f.book_id "
                              "WHERE books.source = ''"),
            "checked_out": one("SELECT COUNT(*) FROM loans WHERE returned_at IS NULL"),
            "reading_now": one("SELECT COUNT(DISTINCT user_id) FROM progress WHERE updated_at > ?",
                               (now - NOW_WINDOW,)),
            "total": {"reading": 0, "listening": 0},
        }
        for r in con.execute("SELECT kind, SUM(seconds) AS s FROM reading_time GROUP BY kind"):
            out["total"][r["kind"]] = r["s"]
        by_day = {d: {"day": d, "reading": 0, "listening": 0} for d in days}
        for r in con.execute("SELECT day, kind, SUM(seconds) AS s FROM reading_time WHERE day >= ? "
                             "GROUP BY day, kind", (days[0],)):
            if r["day"] in by_day:
                by_day[r["day"]][r["kind"]] = r["s"]
        week = days[-WEEK:]
        people = one("SELECT COUNT(DISTINCT user_id) FROM reading_time WHERE day >= ? AND day <= ? AND seconds > 0",
                     (week[0], week[-1]))
    out["days"] = [by_day[d] for d in days]
    out["week"] = {"reading": sum(by_day[d]["reading"] for d in week),
                   "listening": sum(by_day[d]["listening"] for d in week), "people": people}
    return out
