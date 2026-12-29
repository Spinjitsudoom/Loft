"""Leaving Calibre: a books folder that still holds a Calibre library becomes an ordinary Loft folder.

Each Calibre book keeps its details (now Loft's own, so scans don't replace them with what the file
says), and its files move to where Loft files books: Author/Title/Title.ext, or Series/Series #003.ext
for a comic. Then Calibre's own files go: metadata.opf and cover.jpg in its book folders, the folders
once empty, metadata.db and its settings backup. Other files are never removed. If any book file can't
be moved, Calibre's library is kept as it is and the rest can be done by leaving again.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from pathlib import Path

from . import activity, libsettings
from .config import Config
from .db import session
from .inbox import COMICS, _move_new, _why, destination
from .scanner import _scan_lock

log = logging.getLogger(__name__)

CALIBRE_FILES = ("metadata.db", "metadata.db-journal", "metadata.db-wal", "metadata.db-shm",
                 "metadata_db_prefs_backup.json")
FOLDER_FILES = ("metadata.opf", "cover.jpg")
CALIBRE_FOLDER = re.compile(r".* \(\d+\)$")   # "Title (90)"
FIELDS = {"title": "title", "authors": "authors", "series": "series", "series_index": "series_index",
          "description": "description", "publisher": "publisher", "published": "published",
          "language": "language", "tags": "tags"}


def libraries(cfg: Config) -> list[dict]:
    """The books folders that still hold a Calibre library, with how many of Loft's books came from it."""
    out = []
    for root in libsettings.books_dirs(cfg):
        if not (Path(root) / "metadata.db").is_file():
            continue
        with session(cfg.db_path) as con:
            n = con.execute("SELECT COUNT(*) FROM books b WHERE b.calibre_id IS NOT NULL AND EXISTS "
                            "(SELECT 1 FROM book_files f WHERE f.book_id = b.id AND f.root = ?)",
                            (str(root),)).fetchone()[0]
        out.append({"root": str(root), "books": n})
    return out


def _calibre_folders(root: Path) -> list[Path]:
    """Every book folder Calibre's library lists, inside root."""
    try:
        con = sqlite3.connect(f"{(root / 'metadata.db').as_uri()}?mode=ro", uri=True)
        try:
            rows = con.execute("SELECT path FROM books").fetchall()
        finally:
            con.close()
    except sqlite3.Error as e:
        raise ValueError(f"Couldn’t read Calibre’s library: {e}") from None
    base = root.resolve()
    folders = {root / rel for (rel,) in rows
               if rel and (root / rel).resolve().is_relative_to(base) and (root / rel).resolve() != base}
    # Folders Calibre made but no longer lists: "Title (90)" holding its metadata.opf
    folders |= {opf.parent for opf in root.rglob("metadata.opf") if CALIBRE_FOLDER.match(opf.parent.name)}
    return sorted(folders)


def _not_empty(value) -> bool:
    if value in (None, ""):
        return False
    if isinstance(value, str) and value.startswith("["):
        try:
            return bool(json.loads(value))
        except ValueError:
            return True
    return True


def _own_details(book) -> list[str]:
    """The fields Calibre filled in, marked as set so later scans leave them alone."""
    locked = set(json.loads(book["locked"] or "[]"))
    locked |= {name for name, col in FIELDS.items() if _not_empty(book[col])}
    if book["has_cover"]:
        locked.add("cover")
    return sorted(locked)


def _move_book(cfg: Config, root: Path, book) -> tuple[int, list[dict]]:
    with session(cfg.db_path) as con:
        files = con.execute("SELECT id, path, format FROM book_files WHERE book_id = ? AND root = ?",
                            (book["id"], str(root))).fetchall()
    details = {"title": book["title"], "authors": json.loads(book["authors"] or "[]"), "series": book["series"],
               "series_index": book["series_index"]}
    comic = bool(files) and all(f["format"] in COMICS for f in files)
    moved, failed = 0, []
    for f in files:
        source = Path(f["path"])
        try:
            target = destination(root, details, comic, f["format"])
            if source == target:
                continue
            new = _move_new(source, target)
        except (OSError, ValueError) as e:
            failed.append({"path": str(source), "why": _why(e)})
            continue
        st = new.stat()
        with session(cfg.db_path) as con:
            con.execute("UPDATE book_files SET path = ?, size = ?, mtime = ? WHERE id = ?",
                        (str(new), st.st_size, st.st_mtime, f["id"]))
            con.execute("UPDATE file_checks SET mtime = ? WHERE file_id = ?", (st.st_mtime, f["id"]))
        moved += 1
    if not failed:
        with session(cfg.db_path) as con:
            con.execute("UPDATE books SET calibre_id = NULL, locked = ? WHERE id = ?",
                        (json.dumps(_own_details(book)), book["id"]))
    return moved, failed


def _tidy(root: Path, folders: list[Path]) -> list[str]:
    """Remove Calibre's files from its book folders, then the folders once empty. Returns folders kept."""
    left = []
    for folder in folders:
        if not folder.is_dir():
            continue
        for name in FOLDER_FILES:
            (folder / name).unlink(missing_ok=True)
        if any(folder.iterdir()):
            left.append(str(folder))
            continue
        here = folder
        while here != root and here.is_relative_to(root) and not any(here.iterdir()):
            here.rmdir()
            here = here.parent
    return sorted(left)


def leave(cfg: Config, root: str, *, user_id: int | None = None) -> dict:
    """Make a books folder's Calibre books ordinary Loft books and remove Calibre's files.
    Returns {"books", "moved", "failed": [{"path", "why"}], "left": [folders with other files]}."""
    if root not in [str(r) for r in libsettings.books_dirs(cfg)] or not (Path(root) / "metadata.db").is_file():
        raise ValueError("That books folder has no Calibre library")
    base = Path(root)
    with _scan_lock:
        folders = _calibre_folders(base)
        with session(cfg.db_path) as con:
            books = con.execute("SELECT b.* FROM books b WHERE b.calibre_id IS NOT NULL AND EXISTS "
                                "(SELECT 1 FROM book_files f WHERE f.book_id = b.id AND f.root = ?)",
                                (root,)).fetchall()
        moved, failed = 0, []
        for book in books:
            m, f = _move_book(cfg, base, book)
            moved += m
            failed += f
        left: list[str] = []
        if not failed:
            left = _tidy(base, folders)
            for name in CALIBRE_FILES:
                (base / name).unlink(missing_ok=True)
            with session(cfg.db_path) as con:
                con.execute("DELETE FROM meta WHERE key = ?", (f"calibre_mtime:{root}",))
                for r in con.execute("SELECT key FROM check_ignored WHERE kind = 'calibre_missing'").fetchall():
                    if Path(r["key"]).is_relative_to(base):
                        con.execute("DELETE FROM check_ignored WHERE kind = 'calibre_missing' AND key = ?",
                                    (r["key"],))
        with session(cfg.db_path) as con:
            text = (f"left Calibre in {root}: {len(books)} books filed the Loft way" if not failed else
                    f"started leaving Calibre in {root}; {len(failed)} files couldn’t be moved")
            activity.record(con, "loft.calibre_left", text, user_id=user_id,
                            details={"moved": moved, "failed": len(failed), "left": len(left)})
    log.info("Leaving Calibre in %s: %d files moved, %d couldn't be", root, moved, len(failed))
    return {"books": len(books), "moved": moved, "failed": failed, "left": left}
