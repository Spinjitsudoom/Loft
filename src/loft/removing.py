"""Deleting books, or some of their files, that an admin no longer wants in the library.

The files go from the disk for good, with any folder they leave empty inside the books folder.
A book whose last file goes leaves the library. A kept LibriVox recording has no files: it's
only taken out of the library, and comes back if someone opens it from LibriVox again.
"""
from pathlib import Path

from . import activity
from .config import Config
from .db import session
from .scanner import _delete_book, _scan_lock


def _tidy(path: Path, root: Path) -> None:
    """Remove the folders `path` leaves empty, up to (not including) its books folder."""
    here = path.parent
    try:
        while here != root and here.is_relative_to(root) and here.is_dir() and not any(here.iterdir()):
            here.rmdir()
            here = here.parent
    except OSError:
        pass   # a folder that can't be removed is only untidy


def delete_files(cfg: Config, book_id: int, file_ids: list[int], *, user_id: int | None = None) -> dict:
    """Delete these files of the book from the disk; the book too, once it has no file left.
    Returns {"deleted": [file names], "book_gone"}. Raises LookupError for an unknown book and
    ValueError for a file that isn't the book's, or one that couldn't be deleted (files deleted
    before it stay deleted, and the book keeps the rest)."""
    with _scan_lock, session(cfg.db_path) as con:
        book = con.execute("SELECT id, title, calibre_id, source FROM books WHERE id = ?", (book_id,)).fetchone()
        if not book:
            raise LookupError(book_id)
        files = {r["id"]: r for r in con.execute(
            "SELECT id, path, format, root FROM book_files WHERE book_id = ?", (book_id,))}
        if any(fid not in files for fid in file_ids):
            raise ValueError("That file isn’t one of this book’s.")
        deleted, failure = [], None
        for fid in dict.fromkeys(file_ids):
            path = Path(files[fid]["path"])
            try:
                path.unlink(missing_ok=True)
            except OSError as e:
                failure = f"Couldn’t delete {path.name}: {e.strerror or e}"
                break
            con.execute("DELETE FROM book_files WHERE id = ?", (fid,))
            if book["calibre_id"] is not None:   # Calibre goes on listing it; that's no problem to show
                con.execute("INSERT OR IGNORE INTO check_ignored(kind, key) VALUES ('calibre_missing', ?)",
                            (str(path),))
            _tidy(path, Path(files[fid]["root"]))
            deleted.append(path.name)
        gone = not con.execute("SELECT 1 FROM book_files WHERE book_id = ?", (book_id,)).fetchone() \
            and (deleted or not files)
        if gone:
            _delete_book(cfg, con, book_id)
        # Read as "<who> <text> <title> <after> (<files>)" on the Activity page.
        if gone and not files:
            text, details = "removed", {"after": "from the library"}
        elif gone:
            text, details = "deleted", {"fields": deleted}
        elif deleted:
            text, details = ("deleted files of" if len(deleted) > 1 else "deleted a file of"), {"fields": deleted}
        else:
            text = ""
        if text:
            activity.record(con, "books.removed", text, user_id=user_id, book_title=book["title"], details=details)
    if failure:
        raise ValueError(failure)
    return {"deleted": deleted, "book_gone": bool(gone)}


def delete_book(cfg: Config, book_id: int, *, user_id: int | None = None) -> dict:
    """Delete the book and every file it has (a kept recording is only taken out of the library)."""
    with session(cfg.db_path) as con:
        if not con.execute("SELECT 1 FROM books WHERE id = ?", (book_id,)).fetchone():
            raise LookupError(book_id)
        ids = [r["id"] for r in con.execute("SELECT id FROM book_files WHERE book_id = ?", (book_id,))]
    return delete_files(cfg, book_id, ids, user_id=user_id)
