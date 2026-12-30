"""What the library screens show: the home rows, browsing, a book's page and search."""

from __future__ import annotations

import json
import threading
from pathlib import Path

from . import fuzzy
from .config import Config
from .db import session
from .flow import READABLE_FLOW
from .pages import READABLE as PAGE_FORMATS, file_layout, is_arranged
from .reading import get_progress, in_progress, listening_place
from .settings import DEFAULTS, get_settings
from . import shelves as shelf_store
from . import loans, ratings, statuses

RECENT = 12          # beside the daily pick the web app shows the first 5
SERIES_TILES = 6
GENRE_TILES = 6
TILE_COVERS = 3
TAG_MIN_BOOKS = 3
CATCH_ALL_TAGS = ("General", "Fiction", "Nonfiction", "Media Tie-In")   # too broad to be a genre tile
SORTS = {
    "title": "sort_title COLLATE NOCASE, id",
    "added": "added_at DESC, id DESC",
    "author": "author_sort COLLATE NOCASE, sort_title COLLATE NOCASE, id",
    # Highest rated: by the average (books no one has rated last), then by how many rated.
    "rating": "(SELECT AVG(stars) FROM ratings r WHERE r.book_id = books.id) IS NULL, "
              "(SELECT AVG(stars) FROM ratings r WHERE r.book_id = books.id) DESC, "
              "(SELECT COUNT(*) FROM ratings r WHERE r.book_id = books.id) DESC, sort_title COLLATE NOCASE, id",
}
SERIES_ORDER = "COALESCE(series_index, 1e9), sort_title COLLATE NOCASE"
# The library's own books. A kept LibriVox recording (source 'librivox') belongs only to the people
# listening to it: library-wide lists leave it out, personal ones (shelves, statuses, Continue) keep it.
LIBRARY = "books.source = ''"


def book_card(row) -> dict:
    return {
        "id": row["id"],
        "title": row["title"],
        "authors": json.loads(row["authors"] or "[]"),
        "series": row["series"],
        "series_index": row["series_index"],
        "has_cover": bool(row["has_cover"]),
        "color": row["cover_color"],
        "cover_v": int(row["updated_at"]),  # changes when the cover might have, so browsers fetch it again
        "audio": bool(row["source"]),  # an audiobook (from LibriVox), played rather than read
    }


def home(cfg: Config, user) -> dict:
    """The home screen for this person: a hero book, then one row of each kind, in the order they chose.
    Shelves, series and genres come as tiles, not a row of covers each."""
    import time as _time
    from . import picks

    look = get_settings(cfg, user.id)["look"] if user else DEFAULTS["look"]
    reading_now = in_progress(cfg, user.id) if user else []
    rows_by_kind: dict[str, dict | None] = dict.fromkeys(("continue", "pick", "recent", "shelves", "series", "genres"))
    with session(cfg.db_path) as con:
        recent = [book_card(r) for r in con.execute(
            f"SELECT * FROM books WHERE {LIBRARY} ORDER BY {SORTS['added']} LIMIT ?", (RECENT,))]
        if not recent:
            return {"hero": None, "hero_kind": None, "hero_progress": None, "rows": []}
        rows_by_kind["recent"] = {"title": "Recently added", "kind": "recent", "value": None, "books": recent}

        series = con.execute(
            f"SELECT series, COUNT(*) AS n FROM books WHERE series != '' AND {LIBRARY} GROUP BY series "
            "HAVING COUNT(*) >= 2 ORDER BY MAX(added_at) DESC").fetchall()
        if series:
            tiles = [{"title": s["series"], "kind": "series", "value": s["series"], "count": s["n"],
                      "covers": [book_card(r) for r in con.execute(
                          f"SELECT * FROM books WHERE series = ? AND {LIBRARY} ORDER BY {SERIES_ORDER} LIMIT ?",
                          (s["series"], TILE_COVERS))]} for s in series[:SERIES_TILES]]
            rows_by_kind["series"] = {"title": "Your series", "kind": "series", "value": None,
                                      "total": len(series), "tiles": tiles}

        skip = ",".join("?" * len(CATCH_ALL_TAGS))
        genres = [{"title": t["tag"], "kind": "tag", "value": t["tag"], "count": t["n"], "covers": []}
                  for t in con.execute(
                      f"SELECT j.value AS tag, COUNT(*) AS n FROM books, json_each(books.tags) j WHERE {LIBRARY} "
                      f"AND j.value NOT IN ({skip}) GROUP BY j.value HAVING n >= ? ORDER BY n DESC, j.value LIMIT ?",
                      (*CATCH_ALL_TAGS, TAG_MIN_BOOKS, GENRE_TILES))]
        if genres:
            rows_by_kind["genres"] = {"title": "Genres", "kind": "genres", "value": None, "tiles": genres}

        if user:
            chosen = picks.daily(con, user.id, _time.strftime("%Y-%m-%d"))
            if chosen:
                rows_by_kind["pick"] = {"title": "From your shelves today", "kind": "pick", "value": None,
                                        "picks": chosen}

    if user:
        shelf_tiles = _shelf_tiles(cfg, user)
        if shelf_tiles:
            rows_by_kind["shelves"] = {"title": "Your shelves", "kind": "shelves", "value": None, "tiles": shelf_tiles}
    if len(reading_now) >= 2:
        rows_by_kind["continue"] = {"title": "Continue reading", "kind": "continue", "value": None,
                                    "books": [{**card, "progress": p} for card, p in reading_now]}
    rows = [rows_by_kind[r["kind"]] for r in look["home_rows"] if r["visible"] and rows_by_kind.get(r["kind"])]
    if reading_now:
        card, progress = reading_now[0]
        return {"hero": card, "hero_kind": "continue", "hero_progress": progress, "rows": rows}
    return {"hero": recent[0], "hero_kind": "new", "hero_progress": None, "rows": rows}


def _shelf_tiles(cfg: Config, user) -> list[dict]:
    """A tile for each of this person's shelves with books, then Incomplete and Finished."""
    tiles = []
    with session(cfg.db_path) as con:
        for shelf in shelf_store.list_shelves(cfg, user.id):
            if shelf["count"]:
                covers = [book_card(r) for r in con.execute(
                    "SELECT b.* FROM shelf_books sb JOIN books b ON b.id = sb.book_id WHERE sb.shelf_id = ? "
                    "ORDER BY sb.added_at DESC LIMIT ?", (shelf["id"], TILE_COVERS))]
                tiles.append({"title": shelf["name"], "kind": "shelf", "value": str(shelf["id"]),
                              "count": shelf["count"], "covers": covers})
        mine = statuses.statuses_for(con, user.id)

        def having(status: str) -> list[int]:
            return sorted((bid for bid, (s, _) in mine.items() if s == status), key=lambda bid: -mine[bid][1])

        incomplete, finished = having("incomplete"), having("finished")
        # Books stopped partway, to pick up again; then the ones read to the end.
        if incomplete:
            tiles.append({"title": "Incomplete", "kind": "status", "value": "incomplete", "count": len(incomplete),
                          "covers": _cards(con, incomplete[:TILE_COVERS])})
        if finished:
            tiles.append({"title": "Finished", "kind": "finished", "value": "", "count": len(finished),
                          "covers": _cards(con, finished[:TILE_COVERS])})
    return tiles


def _cards(con, ids: list[int]) -> list[dict]:
    """Book cards for these ids, in this order."""
    if not ids:
        return []
    rows = {r["id"]: r for r in con.execute(f"SELECT * FROM books WHERE id IN ({','.join('?' * len(ids))})", ids)}
    return [book_card(rows[i]) for i in ids if i in rows]


def _filter(kind: str | None, value: str | None, user=None, cfg: Config | None = None) -> tuple[str, tuple]:
    if kind in ("shelf", "finished", "status"):
        if user is None:
            raise LookupError(kind)
        if kind in ("finished", "status"):
            # This person's books with a reading status ("finished" is the older way to ask for Finished).
            status = "finished" if kind == "finished" else value
            if status not in statuses.STATUSES:
                raise ValueError(f"Unknown reading status {status!r}")
            with session(cfg.db_path) as con:
                mine = statuses.statuses_for(con, user.id)
            if status == "unread":   # Not started: also every book with no status at all
                others = [bid for bid, (s, _) in mine.items() if s != "unread"]
                return f"WHERE {LIBRARY} AND id NOT IN (SELECT value FROM json_each(?))", (json.dumps(others),)
            return ("WHERE id IN (SELECT value FROM json_each(?))",
                    (json.dumps([bid for bid, (s, _) in mine.items() if s == status]),))
        # Only the person's own shelf: someone else's matches nothing (and list_books says it doesn't exist).
        return ("WHERE id IN (SELECT sb.book_id FROM shelf_books sb JOIN shelves s ON s.id = sb.shelf_id "
                "WHERE s.id = ? AND s.user_id = ?)", (value, user.id))
    if not kind or value is None:
        return f"WHERE {LIBRARY}", ()
    if kind == "series":
        return f"WHERE series = ? AND {LIBRARY}", (value,)
    if kind == "tag":
        return f"WHERE EXISTS (SELECT 1 FROM json_each(books.tags) j WHERE j.value = ?) AND {LIBRARY}", (value,)
    if kind == "author":
        return f"WHERE EXISTS (SELECT 1 FROM json_each(books.authors) j WHERE j.value = ?) AND {LIBRARY}", (value,)
    raise ValueError(f"Unknown filter {kind!r}")


def list_books(cfg: Config, *, kind: str | None, value: str | None, sort: str = "title",
               offset: int = 0, limit: int = 60, user=None) -> dict:
    where, args = _filter(kind, value, user, cfg)
    if kind == "shelf":
        with session(cfg.db_path) as con:
            if not con.execute("SELECT 1 FROM shelves WHERE id = ? AND user_id = ?", (value, user.id)).fetchone():
                raise LookupError(value)
    order = SERIES_ORDER if kind == "series" and sort == "title" else SORTS.get(sort, SORTS["title"])
    with session(cfg.db_path) as con:
        total = con.execute(f"SELECT COUNT(*) FROM books {where}", args).fetchone()[0]
        books = [book_card(r) for r in con.execute(
            f"SELECT * FROM books {where} ORDER BY {order} LIMIT ? OFFSET ?", (*args, limit, offset))]
    return {"total": total, "books": books}


def get_book(cfg: Config, book_id: int, user=None) -> dict | None:
    with session(cfg.db_path) as con:
        row = con.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
        if row is None:
            return None
        files = []
        for f in con.execute("SELECT id, path, format, size, layout FROM book_files WHERE book_id = ? ORDER BY format",
                             (book_id,)):
            entry = {"id": f["id"], "format": f["format"], "size": f["size"], "readable": readable(f["format"]),
                     "name": Path(f["path"]).name}
            if entry["readable"] == "pages":
                entry["layout"] = file_layout(f)
                entry["arranged"] = is_arranged(f)  # the admin changed its page order or hid pages
            files.append(entry)
        series_books = []
        if row["series"]:
            series_books = [book_card(r) for r in con.execute(
                f"SELECT * FROM books WHERE series = ? AND id != ? AND {LIBRARY} ORDER BY {SERIES_ORDER}",
                (row["series"], book_id))]
        rating = ratings.summary(con, book_id, user.id if user else None)
        loan = loans.loan_for(con, user.id if user else None, book_id)
        audio = _audio(con, book_id, user) if row["source"] else False
    return {
        **book_card(row),
        "description": row["description"],
        "publisher": row["publisher"],
        "published": row["published"],
        "language": row["language"],
        "tags": json.loads(row["tags"] or "[]"),
        "files": files,
        "series_books": series_books,
        "progress": get_progress(cfg, user.id, book_id) if user else None,
        "shelves": shelf_store.for_book(cfg, user.id, book_id) if user else [],
        "status": statuses.get_status(cfg, user.id, book_id)["status"] if user else "unread",
        "rating": rating,
        "loan": loan,
        "source": row["source"],
        "details_source": row["details_source"],
        "details_link": row["details_link"],
        "audio": audio,   # an audiobook's chapters and your place in it; False for a book to read
    }


def my_audiobooks(cfg: Config, user) -> list[dict]:
    """This person's audiobooks (ones they have listened to or given a status), the latest first, with
    their length, place and status."""
    with session(cfg.db_path) as con:
        mine = statuses.statuses_for(con, user.id)
        rows = con.execute(
            "SELECT b.*, (SELECT SUM(seconds) FROM audio_tracks t WHERE t.book_id = b.id) AS length, "
            "p.locator, p.page, p.finished, p.position, p.updated_at AS heard_at FROM books b "
            "LEFT JOIN progress p ON p.book_id = b.id AND p.user_id = ? AND p.file_id = 0 "
            "WHERE b.source != '' AND (p.book_id IS NOT NULL OR b.id IN (SELECT value FROM json_each(?)))",
            (user.id, json.dumps(list(mine)))).fetchall()
    books = [{**book_card(r), "seconds": r["length"] or 0.0,
              "place": listening_place(r) if r["heard_at"] is not None else None,
              "position": r["position"] or 0.0,   # how far through the whole book
              "status": mine.get(r["id"], ("unread",))[0],
              "_at": max(r["heard_at"] or 0, mine.get(r["id"], (None, 0))[1])} for r in rows]
    books.sort(key=lambda b: -b.pop("_at"))
    return books


def _audio(con, book_id: int, user) -> dict:
    tracks = [{"number": t["number"], "title": t["title"], "seconds": t["seconds"], "url": t["url"],
               "readers": json.loads(t["readers"] or "[]")}
              for t in con.execute("SELECT * FROM audio_tracks WHERE book_id = ? ORDER BY number", (book_id,))]
    place = None
    if user:
        row = con.execute("SELECT * FROM progress WHERE user_id = ? AND book_id = ? AND file_id = 0",
                          (user.id, book_id)).fetchone()
        if row:
            place = listening_place(row)
    return {"seconds": sum(t["seconds"] for t in tracks), "tracks": tracks, "place": place}


def readable(fmt: str) -> str | None:
    """How the reader shows a format: as page images, as flowing text, or not at all (download only)."""
    if fmt in PAGE_FORMATS:
        return "pages"
    return "flow" if fmt in READABLE_FLOW else None


_indexes: dict[str, tuple[tuple, fuzzy.Index]] = {}   # per database: (what the books were like, the index)
_index_lock = threading.Lock()


def _search_index(cfg: Config, con) -> fuzzy.Index:
    """The word index of the library, built again only when its books have changed (added, removed, or
    any detail edited: every change stamps updated_at)."""
    signature = tuple(con.execute(f"SELECT count(*), max(updated_at), max(id) FROM books WHERE {LIBRARY}").fetchone())
    key = str(cfg.db_path)
    with _index_lock:
        kept = _indexes.get(key)
        if kept and kept[0] == signature:
            return kept[1]
        rows = con.execute("SELECT id, title, sort_title, series, authors, tags, description FROM books "
                           f"WHERE {LIBRARY}").fetchall()
        index = fuzzy.Index({"id": r["id"], "title": r["title"], "sort_title": r["sort_title"], "series": r["series"],
                             "authors": json.loads(r["authors"] or "[]"), "tags": json.loads(r["tags"] or "[]"),
                             "description": r["description"]} for r in rows)
        _indexes[key] = (signature, index)
        return index


def search(cfg: Config, q: str, limit: int = 40) -> list[dict]:
    """Books for the words typed, best match first (fuzzy.py): in any order, with typos, from the title,
    series, authors, tags or description."""
    if not fuzzy.words(q or ""):
        return []
    with session(cfg.db_path) as con:
        ids = _search_index(cfg, con).rank(q, limit)
        if not ids:
            return []
        rows = {r["id"]: r for r in con.execute(
            f"SELECT * FROM books WHERE id IN ({','.join('?' * len(ids))})", ids)}
    return [book_card(rows[i]) for i in ids if i in rows]


def merge_books(cfg: Config, into: int, other: int) -> None:
    """Make one book of two: other's files, shelf places, bookmarks, reading progress, statuses, ratings
    and loans move to into (the newer progress, status or rating wins when someone has both; two open
    loans become one, from the earlier), and other goes. Every detail of into is locked,
    so a Calibre change can't pull them apart again. The files themselves are untouched."""
    import time

    from .editing import FIELDS
    from .scanner import _delete_book

    if into == other:
        raise ValueError("Pick two different books to merge")
    with session(cfg.db_path) as con:
        for book_id in (into, other):
            row = con.execute("SELECT source FROM books WHERE id = ?", (book_id,)).fetchone()
            if not row:
                raise LookupError(book_id)
            if row["source"]:
                raise ValueError("An audiobook from LibriVox can’t be merged with another book")
        con.execute("UPDATE book_files SET book_id = ? WHERE book_id = ?", (into, other))
        con.execute("INSERT OR IGNORE INTO shelf_books(shelf_id, book_id, added_at) "
                    "SELECT shelf_id, ?, added_at FROM shelf_books WHERE book_id = ?", (into, other))
        con.execute("UPDATE bookmarks SET book_id = ? WHERE book_id = ?", (into, other))
        for p in con.execute("SELECT * FROM progress WHERE book_id = ?", (other,)).fetchall():
            mine = con.execute("SELECT updated_at FROM progress WHERE book_id = ? AND user_id = ?",
                               (into, p["user_id"])).fetchone()
            if mine is None or p["updated_at"] > mine["updated_at"]:
                con.execute("INSERT OR REPLACE INTO progress(user_id, book_id, file_id, page, pages, position, "
                            "finished, updated_at, locator) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (p["user_id"], into, p["file_id"], p["page"], p["pages"], p["position"], p["finished"],
                             p["updated_at"], p["locator"]))
        con.execute("INSERT INTO book_status(user_id, book_id, status, set_at) "
                    "SELECT user_id, ?, status, set_at FROM book_status WHERE book_id = ? AND true "
                    "ON CONFLICT(user_id, book_id) DO UPDATE SET status = excluded.status, set_at = excluded.set_at "
                    "WHERE excluded.set_at > book_status.set_at", (into, other))
        # Ratings: someone who rated both copies keeps the rating they gave last.
        con.execute("INSERT INTO ratings(user_id, book_id, stars, rated_at) "
                    "SELECT user_id, ?, stars, rated_at FROM ratings WHERE book_id = ? AND true "
                    "ON CONFLICT(user_id, book_id) DO UPDATE SET stars = excluded.stars, rated_at = excluded.rated_at "
                    "WHERE excluded.rated_at > ratings.rated_at", (into, other))
        # Loans: someone with both copies out has one loan, from when the first went out.
        for o in con.execute("SELECT * FROM loans WHERE book_id = ? AND returned_at IS NULL", (other,)).fetchall():
            mine = con.execute("SELECT id, out_at FROM loans WHERE book_id = ? AND user_id = ? AND returned_at IS NULL",
                               (into, o["user_id"])).fetchone()
            if mine:
                con.execute("UPDATE loans SET out_at = ? WHERE id = ?", (min(mine["out_at"], o["out_at"]), mine["id"]))
                con.execute("DELETE FROM loans WHERE id = ?", (o["id"],))
        con.execute("UPDATE loans SET book_id = ? WHERE book_id = ?", (into, other))
        _delete_book(cfg, con, other)
        con.execute("UPDATE books SET locked = ?, updated_at = ? WHERE id = ?",
                    (json.dumps(sorted([*FIELDS, "cover"])), time.time(), into))
