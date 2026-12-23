"""Covers for books that have none, from Open Library, in the background.

Autofill fetches a cover with the details it fills, but only for the books it looks up. This finds
covers for the rest: books there before autofill was switched on, books it wasn't sure of, matches
that came without a cover, and everything while autofill is off. Online lookups must be on.

For each book: the ISBN inside its file (EPUB, Kindle) asks Open Library's covers directly; failing
that, a title search, taking only a match Loft is sure of. A book that already has a cover, or whose
cover an admin chose (even "no cover"), is never touched. A book not found is asked about again after
RETRY. When Open Library doesn't answer, the pass stops and those books are asked about next time.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path

from . import activity, editing, openlibrary
from .autofill import is_sure
from .config import Config
from .db import session
from .filemeta import read_file_meta
from .libsettings import get_library
from .library import LIBRARY
from .titles import search_title

log = logging.getLogger(__name__)

RETRY = 30 * 24 * 3600      # a book not found is asked about again after this long
GIVE_UP = 3                 # passes stopped at one book before it's set aside like a book not found
PAUSE = 4.0                 # seconds between books: under Open Library's 100 ISBN covers per 5 minutes
WITH_ISBN = ("epub", "mobi", "azw", "azw3")


class Stop(Exception):
    """Open Library didn't answer, or lookups were switched off: the pass ends here."""


def wanting(cfg: Config, now: float | None = None) -> list[int]:
    """Books that have no cover and that the finder may look for one for: oldest first, and any that
    Open Library has failed on after the rest. Books waiting for autofill are left to it while it's on."""
    now = time.time() if now is None else now
    settings = get_library(cfg)
    autofill_on = settings["online_lookups"] and settings["auto_lookup"]
    waiting = "AND id NOT IN (SELECT book_id FROM autofill WHERE state = 'waiting') " if autofill_on else ""
    with session(cfg.db_path) as con:
        rows = con.execute(
            f"SELECT id, locked FROM books WHERE {LIBRARY} AND has_cover = 0 {waiting}"
            "AND id NOT IN (SELECT book_id FROM cover_search WHERE tried_at > ?) "
            "ORDER BY (SELECT fails FROM cover_search WHERE book_id = books.id) IS NOT NULL, "
            "(SELECT fails FROM cover_search WHERE book_id = books.id), id",
            (now - RETRY,)).fetchall()
    return [r["id"] for r in rows if "cover" not in json.loads(r["locked"] or "[]")]


def isbn_of(cfg: Config, book_id: int) -> str:
    """The first ISBN inside one of the book's EPUB or Kindle files; "" if none, or none can be read."""
    with session(cfg.db_path) as con:
        files = con.execute("SELECT path, format FROM book_files WHERE book_id = ? ORDER BY id",
                            (book_id,)).fetchall()
    for f in files:
        if f["format"] not in WITH_ISBN:
            continue
        try:
            isbn = read_file_meta(Path(f["path"]), f["format"]).isbn
        except Exception:
            continue
        if isbn:
            return isbn
    return ""


def _picture(data: bytes | None) -> bytes | None:
    if not data:
        return None
    try:
        editing.check_image(data)
    except ValueError:
        return None
    return data


def _by_title(cfg: Config, row) -> bytes | None:
    authors = json.loads(row["authors"] or "[]")
    try:
        found = openlibrary.search(cfg, title=search_title(row["title"]), author=authors[0] if authors else "")
    except ValueError:
        return None
    for c in found:
        if not c.get("cover_url") or not is_sure(row["title"], authors, c):
            continue
        try:
            return _picture(openlibrary.fetch_cover(cfg, c["cover_url"]))
        except openlibrary.LookupFailed as e:
            if getattr(e.__cause__, "code", None) == 404:
                continue
            raise
    return None


def find(cfg: Config, book_id: int) -> bytes | None:
    """A cover for this book from Open Library, or None. Raises Stop when Open Library can't be asked."""
    with session(cfg.db_path) as con:
        row = con.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
    if row is None:
        return None
    try:
        isbn = isbn_of(cfg, book_id)
        image = _picture(openlibrary.cover_by_isbn(cfg, isbn)) if isbn else None
        return image or _by_title(cfg, row)
    except (openlibrary.LookupFailed, OSError) as e:   # LookupsOff is a LookupFailed
        raise Stop() from e


def _store(cfg: Config, book_id: int, image: bytes) -> bool:
    """Keep the cover, unless the book has gained one (or an admin's choice) since the search began."""
    with session(cfg.db_path) as con:
        row = con.execute("SELECT has_cover, locked FROM books WHERE id = ?", (book_id,)).fetchone()
    if row is None or row["has_cover"] or "cover" in json.loads(row["locked"] or "[]"):
        return False
    try:
        editing.set_cover(cfg, book_id, image)
    except ValueError:
        return False
    return True


def _failed(cfg: Config, book_id: int) -> None:
    """Open Library failed on this book: it goes after the others next time, and after GIVE_UP such
    passes it's set aside as not found, so one book that always fails can't hold up the rest."""
    with session(cfg.db_path) as con:
        if con.execute("SELECT 1 FROM books WHERE id = ?", (book_id,)).fetchone() is None:
            return
        con.execute("INSERT INTO cover_search(book_id, tried_at, fails) VALUES (?, 0, 1) "
                    "ON CONFLICT(book_id) DO UPDATE SET fails = fails + 1", (book_id,))
        con.execute("UPDATE cover_search SET tried_at = ? WHERE book_id = ? AND fails >= ?",
                    (time.time(), book_id, GIVE_UP))


def run(cfg: Config, pause: float = PAUSE) -> int:
    """One pass over the books wanting a cover. Returns how many covers it found."""
    found = 0
    if not get_library(cfg)["online_lookups"]:
        return 0
    for n, book_id in enumerate(wanting(cfg)):
        if n and pause:
            time.sleep(pause)
        try:
            image = find(cfg, book_id)
        except Stop as e:
            if isinstance(e.__cause__, openlibrary.LookupsOff):   # switched off meanwhile: no one's fault
                break
            _failed(cfg, book_id)
            log.info("Stopped looking for covers at book %s: %s", book_id, e.__cause__)
            break
        got = bool(image) and _store(cfg, book_id, image)
        found += got
        with session(cfg.db_path) as con:
            con.execute("INSERT INTO cover_search(book_id, tried_at, found) VALUES (?, ?, ?) "
                        "ON CONFLICT(book_id) DO UPDATE SET tried_at = excluded.tried_at, found = excluded.found, "
                        "fails = 0", (book_id, time.time(), int(got)))
    if found:
        with session(cfg.db_path) as con:
            activity.record(con, "loft.covers", "found a cover for 1 book" if found == 1
                            else f"found covers for {found} books", details={"found": found})
        log.info("Found %d covers on Open Library", found)
    return found


class CoverFinder:
    """Runs a pass in the background whenever it's woken (after each scan), once autofill is idle."""

    def __init__(self, cfg: Config, busy=lambda: False) -> None:
        self.cfg = cfg
        self.busy = busy            # autofill still at work: its new books may get covers from it
        self.running = False
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None

    def trigger(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="loft-covers", daemon=True)
            self._thread.start()
        self._wake.set()

    def _loop(self) -> None:
        while True:
            self._wake.wait()
            self._wake.clear()
            time.sleep(1)           # autofill, woken at the same moment, gets going first
            while self.busy():
                time.sleep(1)
            self.running = True
            try:
                run(self.cfg)
            except Exception:
                log.exception("Finding covers failed")
            finally:
                self.running = False
