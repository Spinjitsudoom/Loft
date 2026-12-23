"""The admin Overview: how much people read and listen, recorded from the place saves Loft already
gets, and the library's figures."""

from __future__ import annotations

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
