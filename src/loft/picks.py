"""From your shelves today: a book this person hasn't started, the same all day, a different one tomorrow.
Books on their own shelves come first, then the next book of a series they've finished one of, then
anything in the library."""

from __future__ import annotations

import hashlib

from . import statuses

NOT_STARTED = (None, "unread", "want")


def daily(con, user_id: int, today: str, limit: int = 12) -> list[dict]:
    """Book cards with a "why", today's pick first; the rest are what "Another pick" shows next."""
    from .library import LIBRARY, SERIES_ORDER, book_card

    mine = statuses.statuses_for(con, user_id)
    started = {r[0] for r in con.execute("SELECT book_id FROM progress WHERE user_id = ?", (user_id,))}

    def fresh(bid: int) -> bool:
        return bid not in started and (mine.get(bid) or (None,))[0] in NOT_STARTED

    def rank(candidate: tuple[int, str]) -> bytes:
        """The same for a book all day, whatever else comes or goes: the pick only changes if it stops
        being a candidate, or a new book happens to rank above it."""
        return hashlib.sha256(f"{user_id}:{today}:{candidate[0]}".encode()).digest()

    groups: list[list[tuple[int, str]]] = []

    # 1. On their own shelves: Want to read wins, else the first of their shelves by name.
    why: dict[int, str] = {}
    for r in con.execute(
            "SELECT sb.book_id, s.kind, s.name FROM shelf_books sb JOIN shelves s ON s.id = sb.shelf_id "
            "WHERE s.user_id = ? ORDER BY s.kind = 'own', s.name COLLATE NOCASE", (user_id,)):
        if r["book_id"] not in why and fresh(r["book_id"]):
            why[r["book_id"]] = "On your Want to read shelf" if r["kind"] == "want" else f"On your shelf {r['name']}"
    groups.append(sorted(why.items()))

    # 2. The next unstarted book of each series they've finished a book of.
    done = [bid for bid, (s, _) in mine.items() if s == "finished"]
    series = sorted({r[0] for r in con.execute(
        f"SELECT series FROM books WHERE series != '' AND id IN ({','.join('?' * len(done))})", done)}) if done else []
    nexts = []
    for name in series:
        for r in con.execute(f"SELECT id FROM books WHERE series = ? AND {LIBRARY} ORDER BY {SERIES_ORDER}", (name,)):
            if fresh(r["id"]):
                nexts.append((r["id"], f"Next in {name}, which you've been reading"))
                break
    groups.append(nexts)

    # 3. Anything in the library they haven't started.
    groups.append([(r["id"], "You haven't started this one yet")
                   for r in con.execute(f"SELECT id FROM books WHERE {LIBRARY} ORDER BY id") if fresh(r["id"])])

    chosen: list[tuple[int, str]] = []
    seen: set[int] = set()
    for group in groups:
        for bid, reason in sorted(group, key=rank):
            if bid not in seen and len(chosen) < limit:
                seen.add(bid)
                chosen.append((bid, reason))
    if not chosen:
        return []
    rows = {r["id"]: r for r in con.execute(
        f"SELECT * FROM books WHERE id IN ({','.join('?' * len(chosen))})", [bid for bid, _ in chosen])}
    return [{**book_card(rows[bid]), "why": reason} for bid, reason in chosen if bid in rows]
