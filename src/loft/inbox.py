"""The inbox: a folder for batches of books (a torrent's worth, often named by hashes). Loft works out
what each file is, files the ones it's sure of into the upload folder under tidy names, sets copies
aside, and lists the rest on the Inbox page for an admin to identify.

Only files in the inbox are ever moved, and only into the upload folder. Nothing is deleted except
by an admin on the Inbox page.
"""

from __future__ import annotations

import errno
import hashlib
import json
import logging
import os
import re
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import activity, autofill, comicmeta, covermatch, covertext, libsettings, lookups, metron, notifications, openlibrary
from .comicmeta import Hints
from .config import Config
from .covers import extract_cover
from .db import session
from .editing import CREDIT, FIELDS
from .filemeta import FileMeta, read_file_meta
from .openlibrary import LookupFailed
from .scanner import _Found, _scan_lock, _set_cover, _upsert_file, _write_book
from .sniff import is_hash, sniff
from .uploads import safe_name

log = logging.getLogger(__name__)

COMICS = {"cbz", "cbr", "cb7"}
COPIES = "Copies"   # the inbox's own folder for copies, never walked


class StopPass(ValueError):
    """A failure every later file would meet too (a full disk): the pass stops and tries again later."""
JUNK_TITLES = {"unknown", "untitled", "calibre", "none", "null", "book", "ebook", "title", "document"}


@dataclass
class Identity:
    state: str                     # "sure", "need" or "lookup" (waiting for a comic database)
    comic: bool
    details: dict = field(default_factory=dict)   # FIELDS (+ details_source/details_link from a match)
    hints: Hints = field(default_factory=Hints)
    reason: str = ""
    match: dict | None = None


def _details(meta: FileMeta) -> dict:
    return {"title": meta.title, "authors": list(meta.authors), "series": meta.series,
            "series_index": meta.series_index, "description": meta.description, "publisher": meta.publisher,
            "published": meta.published, "language": meta.language, "tags": list(meta.tags)}


def _from_match(c: dict) -> dict:
    d = {f: c.get(f) for f in FIELDS if c.get(f) not in (None, "", [])}
    d.setdefault("title", c.get("title") or "")
    d.setdefault("authors", [])
    if c.get("source") in lookups.COMIC_SOURCES and c.get("link"):
        d["details_source"], d["details_link"] = c["source"], c["link"]
    return d


def _usable_name(text: str) -> bool:
    t = (text or "").strip()
    return bool(t) and not is_hash(t) and bool(re.search(r"[^\W\d_]", t))


def _good_title(title: str, path: Path) -> bool:
    t = (title or "").strip()
    return _usable_name(t) and t.casefold() not in JUNK_TITLES and t != path.stem and not is_hash(t.split(".")[0])


def _alone(path: Path) -> bool:
    """Whether the file is the only one in its folder (so the folder names it, not a whole batch)."""
    try:
        return not any(p != path and p.is_file() and not p.name.startswith(".") for p in path.parent.iterdir())
    except OSError:
        return False


def names(path: Path, inbox: Path, comic: bool) -> list[str]:
    """Where a name may be found, in order: the file's own name (unless a hash or only digits), for a
    comic the name inside its archive, and the folder it sits in inside the inbox."""
    out = []
    if _usable_name(path.stem):
        out.append(path.stem)
    if comic:
        inner = comicmeta.inner_name(path)
        if _usable_name(inner):
            out.append(inner)
    parent = path.parent
    if parent != inbox and parent.is_relative_to(inbox) and _usable_name(parent.name) and _alone(path):
        out.append(parent.name)
    seen: list[str] = []
    return [n for n in out if not (n in seen or seen.append(n))]


def _online(cfg: Config) -> bool:
    return bool(libsettings.get_library(cfg)["online_lookups"])


def _splits(name: str) -> list[tuple[str, list[str]]]:
    """A folder name as a title, and as "Title - Author" or "Author - Title"."""
    out = [(name, [])]
    for sep in (" - ", " – ", " by "):
        if sep in name:
            a, b = (x.strip() for x in name.split(sep, 1))
            out += [(a, [b]), (b, [a])] if sep != " by " else [(a, [b])]
    return out


def _refused(e: Exception) -> bool:
    """A source said no to the key or account itself: asking again won't help; the owner must."""
    return type(e).__name__ == "KeyRefused"


def _book(cfg: Config, path: Path, fmt: str, inbox: Path, ask: bool = True) -> Identity:
    meta = read_file_meta(path, fmt)
    mine = _details(meta)
    if _good_title(meta.title, path) and meta.authors and not meta.title_from_name:
        return Identity("sure", False, mine)
    if not _online(cfg):
        return Identity("need", False, mine, reason="No title and author inside")
    if not ask:
        return Identity("lookup", False, mine, reason="Waiting for the book sources to answer")
    authors = [a for a in meta.authors if _usable_name(a)]
    known = names(path, inbox, comic=False)
    try:
        if meta.isbn:
            # A file can carry another book's ISBN: a match needs the author or a name to agree too.
            for c in lookups.search(cfg, isbn=meta.isbn):
                if (authors and any(autofill.same_person(a, b) for a in authors for b in c.get("authors") or [])) \
                        or any(autofill.is_sure(t, a, c) for n in known for t, a in _splits(n)):
                    return Identity("sure", False, _from_match(c), match=c)
        for n in known:
            for title, author in _splits(n):
                for c in lookups.search(cfg, title=title, author=(author or authors or [""])[0]):
                    if autofill.is_sure(title, author or authors, c):
                        return Identity("sure", False, _from_match(c), match=c)
    except LookupFailed as e:
        return Identity("need" if _refused(e) else "lookup", False, mine, reason=str(e))
    reason = f"Not sure what “{known[0]}” is" if known else "No title and author inside"
    return Identity("need", False, mine, reason=reason)


def _first_page(path: Path) -> str:
    from . import comics
    try:
        pages = comics.page_names(path)
    except Exception:
        return ""
    return Path(pages[0]).stem if pages else ""


def _comic(cfg: Config, path: Path, inbox: Path) -> Identity:
    found = comicmeta._comicinfo(path)
    if found:
        meta, hints = found
        if (hints.series and hints.number) or _good_title(meta.title, path):
            return Identity("sure", True, _details(meta), hints)
    parsed = [(n, *r) for n in names(path, inbox, comic=True) if (r := comicmeta.parse_name(n))]
    for _, meta, hints in parsed:
        if comicmeta.name_sure(hints):
            return Identity("sure", True, _details(meta), hints)
    if parsed:
        name, meta, hints = next((p for p in parsed if p[2].number), parsed[0])
        guess, reason = _details(meta), f"Inside: “{name}”" if name == comicmeta.inner_name(path) else f"Named “{name}”"
    else:
        hints, guess = Hints(), {"title": "", "authors": []}
        page = _first_page(path)
        reason = f"Pages only say “{page}”" if page else "No name inside or outside"
    # Another copy of a comic the library already has: its cover says so, with no database asked.
    twin = library_copy(cfg, path, hints) if hints.series and hints.number else None
    if twin is not None:
        return Identity("sure", True, twin, hints, "Its cover matches a comic already in the library")
    # Nothing to search by: what the cover says (the cover-text add-on). Only a cover match can then decide.
    from_cover = None if parsed else covertext.cover_hints(cfg, path)
    if from_cover:
        title, hints, says = from_cover
        guess, reason = {"title": title, "authors": []}, f"Its cover says “{says}”"
    dbs = autofill.comic_sources_set(cfg) if _online(cfg) else []
    if not (parsed or from_cover) or not dbs:
        return Identity("need", True, guess, hints, reason)
    if any(m.limited() for m in dbs):
        return Identity("lookup", True, guess, hints, reason)
    failed: list[str] = []
    errors: list = []
    try:
        cands = lookups.search(cfg, title=guess["title"], comic=True, hints=hints, failed=failed, errors=errors)
    except LookupFailed as e:
        if _refused(e):
            return Identity("need", True, guess, hints, str(e))
        return Identity("lookup", True, guess, hints, reason)
    sure = [] if from_cover else [c for c in cands if c.get("source") in lookups.COMIC_SOURCES
                                  and autofill.comic_sure(guess["title"], hints, c)]
    chosen, why = covermatch.pick(cfg, covermatch.file_cover(path), cands, sure,
                                 match=covermatch.TEXT_MATCH if from_cover else covermatch.MATCH)
    if chosen is not None:
        return Identity("sure", True, _from_match(chosen), hints, match=chosen)
    reason = why or reason
    refused = {n: e for n, e in errors if n in lookups.COMIC_SOURCES and _refused(e)}
    waiting = [n for n in failed if n in lookups.COMIC_SOURCES and n not in refused]
    if waiting or any(m.limited() for m in dbs):
        return Identity("lookup", True, guess, hints, reason)
    if refused:
        return Identity("need", True, guess, hints, str(next(iter(refused.values()))))
    return Identity("need", True, guess, hints, reason)


def identify(cfg: Config, path: Path, fmt: str, inbox: Path, ask_books: bool = True) -> Identity:
    """What book the file is, and whether Loft is sure enough to file it. ask_books=False: the book
    sources didn't answer earlier in this pass, so a book that needs them waits instead of asking."""
    if fmt in COMICS:
        return _comic(cfg, path, inbox)
    return _book(cfg, path, fmt, inbox, ask_books)


# ---------- filing, and copies ----------

def remember(cfg: Config, path: Path, fmt: str | None, *, state: str = "waiting", same_book: int | None = None) -> int:
    """The inbox row for a file (made, or brought up to date), by its path. Returns its id."""
    st = path.stat()
    now = time.time()
    with session(cfg.db_path) as con:
        con.execute("INSERT INTO inbox(path, size, mtime, seen_at, state, fmt, same_book) VALUES (?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(path) DO UPDATE SET fmt = excluded.fmt, state = excluded.state, "
                    "same_book = excluded.same_book",
                    (str(path), st.st_size, st.st_mtime, now, state, fmt, same_book))
        return con.execute("SELECT id FROM inbox WHERE path = ?", (str(path),)).fetchone()["id"]


def file_path(cfg: Config, row_id: int) -> Path | None:
    """The file of an inbox row, if it's still there and inside the inbox."""
    try:
        path = Path(_row(cfg, row_id)["path"])
    except (LookupError, ValueError):
        return None
    return path if path.is_file() else None


def _row(cfg: Config, row_id: int) -> dict:
    """An inbox row whose file is inside the inbox (Loft never moves or deletes anything else)."""
    with session(cfg.db_path) as con:
        r = con.execute("SELECT * FROM inbox WHERE id = ?", (row_id,)).fetchone()
    if r is None:
        raise LookupError("That file isn’t in the inbox any more")
    folder = libsettings.inbox_dir(cfg)
    if folder is None:
        raise ValueError("There’s no inbox set in Library settings")
    if not Path(r["path"]).resolve().is_relative_to(folder.resolve()):
        raise ValueError("That file isn’t inside the inbox")
    return dict(r)


def _set(cfg: Config, row_id: int, **values) -> None:
    with session(cfg.db_path) as con:
        con.execute(f"UPDATE inbox SET {', '.join(f'{k} = ?' for k in values)} WHERE id = ?", (*values.values(), row_id))


def _number_text(index) -> str:
    """3.0 is "003", 12.5 is "012.5"."""
    n = float(index)
    if n.is_integer():
        return f"{int(n):03d}"
    whole, _, part = f"{n}".partition(".")
    return f"{int(whole):03d}.{part}"


def destination(upload_dir: Path, details: dict, comic: bool, fmt: str, volume: int | None = None) -> Path:
    """Where a file is filed: Author/Title/Title.ext for a book; Series/Series #003.ext for a comic
    (Series v2/… with a volume; Series/Title.ext without a number). Never outside the upload folder."""
    title = safe_name(details.get("title") or "", "Untitled")
    series = (details.get("series") or "").strip()
    if comic and series:
        # "Series v2" only for a later run: volume 1 is the first, and ComicInfo often puts a year there
        folder_name = safe_name(f"{series} v{volume}" if volume and 2 <= volume <= 99 else series, "Untitled")
        index = details.get("series_index")
        name = f"{folder_name} #{_number_text(index)}" if index is not None else title
        target = upload_dir / folder_name / f"{safe_name(name, 'Untitled')}.{fmt}"
    else:
        author = safe_name((details.get("authors") or [""])[0], "Unknown author")
        target = upload_dir / author / title / f"{title}.{fmt}"
    if not target.resolve().is_relative_to(upload_dir.resolve()):
        raise ValueError("That title or author can’t be used as a folder name")
    return target


def _free(target: Path) -> Path:
    n = 1
    while True:
        candidate = target if n == 1 else target.with_name(f"{target.stem} ({n}){target.suffix}")
        if not candidate.exists():
            return candidate
        n += 1


def _move_new(source: Path, target: Path) -> Path:
    """Move source to target, or "target (2)" and so on; never overwrites. On another drive: copy, check
    the size, then remove the original. If anything fails the original stays where it was."""
    target.parent.mkdir(parents=True, exist_ok=True)
    candidate = _free(target)
    try:
        os.rename(source, candidate)
        return candidate
    except OSError as e:
        if e.errno != errno.EXDEV:
            raise
    from .uploads import _copy_new
    saved = _copy_new(source, candidate)
    if saved.stat().st_size != source.stat().st_size:
        saved.unlink(missing_ok=True)
        raise OSError(errno.EIO, "The copy came out a different size")
    try:
        source.unlink()
    except OSError:
        saved.unlink(missing_ok=True)   # the original stays where it was; no stray copy in the library
        raise
    return saved


def _why(e: Exception) -> str:
    return getattr(e, "strerror", None) or str(e) or type(e).__name__


# ---------- uploading into the inbox ----------

NO_INBOX = "Choose an inbox folder in Library settings first."
BAD_PATH = "That file’s path can’t be used."
MISSING = "The inbox folder isn’t there."
_UNSAFE = re.compile(r'[<>:"|?*\x00-\x1f]')   # characters Windows can't store in a name


def upload_target(cfg: Config, rel: str) -> tuple[Path, Path]:
    """Where an uploaded file goes: (the hidden name it's written under, its place in the inbox).

    `rel` is the file's path inside the batch, like "1168000/abc.cbz". Folders are made as needed.
    ValueError carries the plain message."""
    folder = libsettings.inbox_dir(cfg)
    if folder is None:
        raise ValueError(NO_INBOX)
    if not folder.is_dir():
        raise ValueError(MISSING)          # an unmounted share: never fill the disk under it
    raw = rel or ""
    if not raw or raw.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:[\\/]", raw):
        raise ValueError(BAD_PATH)
    parts = []
    for part in raw.replace("\\", "/").split("/"):
        if part in ("", ".", "..") or part.startswith("."):
            raise ValueError(BAD_PATH)     # hidden parts would never be sorted by the inbox
        part = _UNSAFE.sub("_", part).rstrip(" .")   # Windows drops trailing dots and spaces
        if not part:
            raise ValueError(BAD_PATH)
        parts.append(part)
    if parts[0] == COPIES:
        raise ValueError(BAD_PATH)         # the Copies folder is never walked
    final = folder.joinpath(*parts)
    try:
        inside = final.resolve().is_relative_to(folder.resolve())
    except OSError:
        inside = False
    if not inside:
        raise ValueError(BAD_PATH)
    try:
        final.parent.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise ValueError(f"Couldn’t save it: {_why(e)}") from None
    temp = final.parent / f".upload-{os.urandom(6).hex()}.uploading"   # short: a long name must still fit
    return temp, final


def write_chunk(f, chunk: bytes) -> None:
    """Write part of an upload (on a worker thread: the inbox may be a slow network share)."""
    f.write(chunk)


def drop_temp(temp: Path) -> None:
    """Remove a half-sent upload, whatever state its drive is in."""
    try:
        temp.unlink(missing_ok=True)
    except OSError:
        pass


def finish_upload(temp: Path, final: Path) -> Path:
    """Give a completely uploaded file its name; a taken name becomes "name (2)". Never overwrites."""
    target = _free(final)
    temp.rename(target)
    return target


def file_one(cfg: Config, row_id: int, details: dict, *, locked: list[str], volume: int | None = None,
             cover_url: str | None = None) -> int:
    """File an inbox file: move it into the upload folder under its tidy name and add it to the library.
    Returns the new book's id. On failure the original stays in the inbox, the row says why, and
    ValueError is raised."""
    r = _row(cfg, row_id)
    source, fmt = Path(r["path"]), r["fmt"]
    comic = fmt in COMICS
    full = {"title": "", "authors": [], "series": "", "series_index": None, "description": "", "publisher": "",
            "published": "", "language": "", "tags": [], **{k: v for k, v in details.items() if k in (*FIELDS, *CREDIT)}}
    if not full["series"]:
        full["series_index"] = None
    upload_dir = Path(libsettings.get_library(cfg)["upload_dir"] or "")
    if not str(upload_dir) or not upload_dir.is_dir():
        reason = f"Loft can’t find the folder uploads go into ({upload_dir}). Check Library settings."
        _set(cfg, row_id, state="failed", reason=reason)
        raise ValueError(reason)
    image = None
    if cover_url:
        try:
            image = openlibrary.fetch_cover(cfg, cover_url)
        except (LookupFailed, ValueError):
            image = None
    with _scan_lock:   # a scan mustn't meet the file before its book exists
        try:
            target = destination(upload_dir, full, comic, fmt, volume)
            saved = _move_new(source, target)
        except (OSError, ValueError) as e:
            reason = f"Couldn’t move it into {upload_dir}: {_why(e)}"
            _set(cfg, row_id, state="failed", reason=reason)
            if getattr(e, "errno", None) == errno.ENOSPC:
                raise StopPass(reason) from None
            raise ValueError(reason) from None
        try:
            st = saved.stat()
            with session(cfg.db_path) as con:
                book_id = _write_book(con, None, title=full["title"] or saved.stem, authors=full["authors"],
                                      author_sort="", series=full["series"], series_index=full["series_index"],
                                      description=full["description"], publisher=full["publisher"],
                                      published=full["published"], language=full["language"], tags=full["tags"],
                                      calibre_id=None, added_at=time.time(), locked=list(locked))
                if full.get("details_source"):
                    con.execute("UPDATE books SET details_source = ?, details_link = ? WHERE id = ?",
                                (full["details_source"], full.get("details_link") or "", book_id))
                _set_cover(cfg, con, book_id, image or extract_cover(saved, fmt))
                _upsert_file(con, book_id, saved, _Found(fmt, st.st_size, st.st_mtime), upload_dir)
                con.execute("INSERT OR IGNORE INTO autofill(book_id, state) VALUES (?, 'waiting')", (book_id,))
                con.execute("UPDATE inbox SET state = 'filed', reason = '', same_book = ? WHERE id = ?", (book_id, row_id))
        except Exception as e:
            try:
                os.rename(saved, source) if not source.exists() else None   # put it back
            except OSError:
                log.exception("Couldn't put %s back in the inbox", saved)
            reason = f"Couldn’t add it to the library: {_why(e)}"
            _set(cfg, row_id, state="failed", reason=reason)
            raise ValueError(reason) from None
    return book_id


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def find_copy(cfg: Config, path: Path, size: int) -> int | None:
    """The book that already has a file with these very bytes (same size first, then the same hash)."""
    with session(cfg.db_path) as con:
        same_size = con.execute("SELECT book_id, path FROM book_files WHERE size = ?", (size,)).fetchall()
    if not same_size:
        return None
    mine = digest(path)
    for r in same_size:
        other = Path(r["path"])
        try:
            if other != path and other.is_file() and digest(other) == mine:
                return r["book_id"]
        except OSError:
            continue
    return None


def library_copy(cfg: Config, path: Path, hints: Hints) -> dict | None:
    """The details of a comic already in the library with this series name and number and this file's
    cover; None if there's none. "Uncanny X-Men Annual 015" needs no year when the library has #15."""
    try:
        number = float(comicmeta._number(hints.number))
    except ValueError:
        return None
    ours = comicmeta.words(hints.series)
    with session(cfg.db_path) as con:
        rows = con.execute("SELECT * FROM books WHERE source = '' AND series != '' AND series_index = ? ORDER BY id",
                           (number,)).fetchall()
    rows = [r for r in rows if ours and comicmeta.words(r["series"]) == ours]
    cover = covermatch.file_cover(path) if rows else None
    mine = covermatch.fingerprint(cover) if cover else None
    if mine is None:
        return None
    for r in rows:
        theirs = autofill._comic_file(cfg, r["id"])
        picture = covermatch.file_cover(theirs) if theirs else None
        found = covermatch.fingerprint(picture) if picture else None
        if found is not None and covermatch.distance(mine, found) <= covermatch.MATCH:
            return {"title": r["title"], "authors": json.loads(r["authors"] or "[]"), "series": r["series"],
                    "series_index": r["series_index"], "description": "", "publisher": r["publisher"] or "",
                    "published": r["published"] or "", "language": r["language"] or "", "tags": []}
    return None


def same_book(cfg: Config, details: dict, comic: bool, hints: Hints) -> int | None:
    """A book already in the library that this file is another copy or kind of: the same comic series
    and number, or the same title and an author in common."""
    with session(cfg.db_path) as con:
        if comic and details.get("series") and details.get("series_index") is not None:
            r = con.execute("SELECT id FROM books WHERE source = '' AND lower(series) = lower(?) AND series_index = ? "
                            "ORDER BY id LIMIT 1", (details["series"], float(details["series_index"]))).fetchone()
            return r["id"] if r else None
        title, authors = (details.get("title") or "").strip(), details.get("authors") or []
        if not title or not authors:
            return None
        rows = con.execute("SELECT id, authors FROM books WHERE source = '' AND lower(title) = lower(?) ORDER BY id",
                           (title,)).fetchall()
    for r in rows:
        theirs = json.loads(r["authors"] or "[]")
        if any(autofill.same_person(a, b) for a in authors for b in theirs):
            return r["id"]
    return None


def attach(cfg: Config, row_id: int) -> int:
    """Add an inbox file to the book it's another kind of: moved next to that book's file, named like
    it, and listed as another file of the same book."""
    r = _row(cfg, row_id)
    book_id, source, fmt = r["same_book"], Path(r["path"]), r["fmt"]
    with session(cfg.db_path) as con:
        first = con.execute("SELECT path, root FROM book_files WHERE book_id = ? ORDER BY id LIMIT 1", (book_id,)).fetchone()
    if book_id is None or first is None or not fmt:
        raise ValueError("That book isn’t in the library any more")
    existing = Path(first["path"])
    with _scan_lock:
        try:
            saved = _move_new(source, existing.with_name(f"{existing.stem}.{fmt}"))
        except OSError as e:
            reason = f"Couldn’t move it next to the book: {_why(e)}"
            _set(cfg, row_id, state="failed", reason=reason)
            raise ValueError(reason) from None
        st = saved.stat()
        with session(cfg.db_path) as con:
            _upsert_file(con, book_id, saved, _Found(fmt, st.st_size, st.st_mtime), Path(first["root"]))
            con.execute("UPDATE inbox SET state = 'filed', reason = '' WHERE id = ?", (row_id,))
    return book_id


def to_copies(cfg: Config, row_id: int) -> Path:
    """Set a copy aside in the inbox's Copies folder (never deleted)."""
    r = _row(cfg, row_id)
    folder = libsettings.inbox_dir(cfg)
    if folder is None:
        raise ValueError("There’s no inbox set in Library settings")
    source = Path(r["path"])
    try:
        moved = _move_new(source, folder / COPIES / source.name)
    except OSError as e:
        raise ValueError(f"Couldn’t move it to Copies: {_why(e)}") from None
    with session(cfg.db_path) as con:
        st = moved.stat()
        con.execute("UPDATE inbox SET path = ?, size = ?, mtime = ?, state = 'copy' WHERE id = ?",
                    (str(moved), st.st_size, st.st_mtime, row_id))
    return moved


# ---------- the pass ----------

SETTLE = 60            # seconds a file's size and time must hold still before Loft touches it
RETRY = 3600           # a file whose filing failed is tried again after an hour
STILL_COPYING = 347155200   # before 1981: robocopy and others stamp 1980 on a file they're still writing
LEFT_ALONE = {"need", "same", "copy", "notbook", "cantopen"}   # until the owner acts, or the file changes
NEEDS_YOU = ("need", "same", "failed")
_pass_lock = threading.Lock()


def _db_name(module) -> str:
    return "Metron" if module is metron else "Comic Vine"


def _walk(folder: Path) -> list[Path]:
    """Every file in the inbox, oldest first; not its Copies folder, nor hidden files or folders."""
    found = []
    for here, dirs, files in os.walk(folder):
        top = Path(here) == folder
        dirs[:] = [d for d in dirs if not d.startswith(".") and not (top and d == COPIES)]
        found += [Path(here) / f for f in files if not f.startswith(".")]

    def age(p: Path) -> float:
        try:
            return p.stat().st_mtime
        except OSError:
            return 0.0
    return sorted(found, key=age)


def _counts(con) -> dict:
    return {r["state"]: r["n"] for r in con.execute("SELECT state, COUNT(*) AS n FROM inbox GROUP BY state")}


def _resting(cfg: Config) -> bool:
    return any(m.limited() for m in autofill.comic_sources_set(cfg))


def _settle(cfg: Config, path: Path, now: float) -> int | None:
    """The row for a file that has held still long enough to work on, else None (and the look is noted)."""
    try:
        st = path.stat()
    except OSError:
        return None
    with session(cfg.db_path) as con:
        r = con.execute("SELECT * FROM inbox WHERE path = ?", (str(path),)).fetchone()
        if r is None:
            con.execute("INSERT INTO inbox(path, size, mtime, seen_at, state) VALUES (?, ?, ?, ?, 'waiting')",
                        (str(path), st.st_size, st.st_mtime, now))
            return None
        changed = (r["size"], r["mtime"]) != (st.st_size, st.st_mtime) or st.st_mtime < STILL_COPYING
        if changed or r["state"] == "filed":
            # a new file (or one back again after filing), or one still being copied in: from the start
            con.execute("UPDATE inbox SET size = ?, mtime = ?, seen_at = ?, state = 'waiting', reason = '', "
                        "guess = '{}', hints = '{}', same_book = NULL, digest = NULL WHERE id = ?",
                        (st.st_size, st.st_mtime, now, r["id"]))
            return None
        state = r["state"]
        if state in LEFT_ALONE:
            return None
        if state == "waiting" and now - r["seen_at"] < SETTLE:
            return None
        if state == "failed" and now - r["seen_at"] < RETRY:
            return None
        if state == "lookup" and (r["fmt"] or "") in COMICS and _resting(cfg):
            return None   # the comic databases are resting: don't reopen it until they answer again
        return r["id"]


def _digest_of(cfg: Config, row_id: int, path: Path, known: str | None) -> str:
    if known:
        return known
    d = digest(path)
    _set(cfg, row_id, digest=d)
    return d


def _twin(cfg: Config, row_id: int, path: Path, size: int) -> str | None:
    """The name of a file already in the inbox (met in this pass or an earlier one) with these very bytes."""
    with session(cfg.db_path) as con:
        rows = con.execute("SELECT id, path, digest FROM inbox WHERE size = ? AND id != ? "
                           "AND state NOT IN ('filed', 'copy', 'waiting')", (size, row_id)).fetchall()
        mine = con.execute("SELECT digest FROM inbox WHERE id = ?", (row_id,)).fetchone()["digest"]
    for r in rows:
        other = Path(r["path"])
        try:
            if other.is_file() and _digest_of(cfg, r["id"], other, r["digest"]) == (
                    mine := _digest_of(cfg, row_id, path, mine)):
                return other.name
        except OSError:
            continue
    return None


def _work_on(cfg: Config, folder: Path, row_id: int, path: Path, down: set) -> str:
    """Decide one settled file: file it, set it aside, or list it. Returns its new state."""
    fmt, kind = sniff(path, allow_txt=libsettings.allow_txt(cfg))
    if kind != "book":
        reason = {"cantopen": "Loft can’t open this kind of file yet",
                  "damaged": "The file is damaged or cut short"}.get(kind, "Not a book")
        state = "notbook" if kind == "notbook" else "cantopen"
        _set(cfg, row_id, state=state, fmt=fmt, reason=reason)
        return state
    _set(cfg, row_id, fmt=fmt)
    size = path.stat().st_size
    # the same bytes as a file already in the library, or as one already in the inbox
    copy_of = find_copy(cfg, path, size)
    twin = None if copy_of is not None else _twin(cfg, row_id, path, size)
    if copy_of is not None or twin is not None:
        _set(cfg, row_id, same_book=copy_of,
             reason=f"The same file as {twin}" if twin is not None else "Already in the library")
        to_copies(cfg, row_id)
        return "copy"
    found = identify(cfg, path, fmt, folder, ask_books="books" not in down)
    if found.state == "lookup" and not found.comic:
        down.add("books")   # the book sources aren't answering: the rest of this pass doesn't ask
    guess = json.dumps(found.details)
    hints = json.dumps(asdict(found.hints))
    if found.state == "sure":
        other = same_book(cfg, found.details, found.comic, found.hints)
        if other is not None:
            _set(cfg, row_id, state="same", same_book=other, guess=guess, hints=hints,
                 reason="This book may already be in the library")
            return "same"
        try:
            file_one(cfg, row_id, found.details, locked=[], volume=found.hints.volume,
                     cover_url=(found.match or {}).get("cover_url"))
        except StopPass:
            raise
        except ValueError:
            return "failed"
        return "filed"
    _set(cfg, row_id, state=found.state, guess=guess, hints=hints, reason=found.reason)
    return found.state


def refuse_copy(cfg: Config, row_id: int) -> None:
    """Hand filing never adds a second copy of the very same file."""
    r = _row(cfg, row_id)
    path = Path(r["path"])
    book_id = find_copy(cfg, path, path.stat().st_size)
    if book_id is not None:
        with session(cfg.db_path) as con:
            t = con.execute("SELECT title FROM books WHERE id = ?", (book_id,)).fetchone()
        raise ValueError(f"It’s the same file as “{t['title'] if t else 'a book'}”, already in the library. "
                         "Move it to Copies instead.")


REOPEN = "2026-12-28.2"     # bump when an update decides comics better; they're then looked at again
REOPENED = "inbox_comics_reopened"


def reopen_comics(cfg: Config, tool: str | None = None) -> int:
    """Comics the inbox left for the owner are decided again: once after an update that matches comics
    better (REOPEN), and again whenever the program that unpacks RAR changes. Returns how many."""
    from .comics import rar_tool
    stamp = f"{REOPEN}|{rar_tool() if tool is None else tool}"
    with session(cfg.db_path) as con:
        done = con.execute("SELECT value FROM meta WHERE key = ?", (REOPENED,)).fetchone()
        if done and done["value"] == stamp:
            return 0
        n = con.execute("UPDATE inbox SET state = 'waiting', seen_at = 0 WHERE state = 'need' AND fmt IN "
                        f"({', '.join('?' * len(COMICS))})", tuple(COMICS)).rowcount
        con.execute("INSERT INTO meta(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (REOPENED, stamp))
    return n


def run(cfg: Config, now: float | None = None) -> dict:
    """One pass over the inbox. Returns how many files are in each state ({} with no inbox)."""
    folder = libsettings.inbox_dir(cfg)
    if folder is None or not folder.is_dir():
        return {}
    now = time.time() if now is None else now
    with _pass_lock:
        reopen_comics(cfg)
        with session(cfg.db_path) as con:
            before = sum(_counts(con).get(s, 0) for s in NEEDS_YOU)
        filed, down = 0, set()
        upload = libsettings.get_library(cfg)["upload_dir"]
        if not upload or not Path(upload).is_dir():
            log.warning("Inbox: the folder uploads go into (%s) isn't there; nothing filed this time", upload)
            with session(cfg.db_path) as con:
                return _counts(con)
        for path in _walk(folder):
            row_id = _settle(cfg, path, now)
            if row_id is None:
                continue
            try:
                state = _work_on(cfg, folder, row_id, path, down)
            except StopPass:            # a full disk: every later file would fail too
                _set(cfg, row_id, seen_at=now)
                break
            except Exception as e:      # one bad file never stops the pass
                log.exception("Inbox: couldn't work out %s", path)
                _set(cfg, row_id, state="failed", reason=_why(e), seen_at=now)
                continue
            if state == "failed":
                _set(cfg, row_id, seen_at=now)   # tried again after RETRY
            filed += state == "filed"
        with session(cfg.db_path) as con:
            for r in con.execute("SELECT id, path FROM inbox WHERE state != 'filed'").fetchall():
                if not Path(r["path"]).exists():     # removed or moved by hand
                    con.execute("DELETE FROM inbox WHERE id = ?", (r["id"],))
            counts = _counts(con)
            waiting = sum(counts.get(s, 0) for s in NEEDS_YOU)
            if filed:
                activity.record(con, "loft.inbox", f"filed {filed} book{'s' if filed != 1 else ''} from the inbox")
            if waiting > before:
                notifications.notify(con, notifications.admins(con), "inbox",
                                     f"{waiting} book{'s' if waiting != 1 else ''} in the inbox "
                                     f"need{'s' if waiting == 1 else ''} you", "#/inbox")
    return counts


def comics_waiting(cfg: Config) -> bool:
    """Whether comics in the inbox are waiting for a comic database (the inbox has first call on them)."""
    with session(cfg.db_path) as con:
        return con.execute("SELECT 1 FROM inbox WHERE state = 'lookup' AND fmt IN ('cbz', 'cbr', 'cb7') LIMIT 1"
                           ).fetchone() is not None


def summary(cfg: Config) -> dict:
    folder = libsettings.inbox_dir(cfg)
    with session(cfg.db_path) as con:
        counts = _counts(con)
    resting = [_db_name(m) for m in autofill.comic_sources_set(cfg) if m.limited()] if counts.get("lookup") else []
    return {"dir": str(folder) if folder else "", "seen": sum(counts.values()), "counts": counts,
            "waiting_for": resting}


class Inboxer:
    """Runs the inbox pass in the background whenever it's woken (after each scan, or when asked)."""

    def __init__(self, cfg: Config, after=None) -> None:
        self.cfg = cfg
        self.running = False
        self._after = after            # wakes autofill once something was filed
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None

    def trigger(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="loft-inbox", daemon=True)
            self._thread.start()
        self._wake.set()

    def _loop(self) -> None:
        again = None     # when files were left waiting to settle, come back for them by itself
        last = None      # ...but only while passes change something (a 1980 date never settles)
        while True:
            self._wake.wait(timeout=again)
            self._wake.clear()
            self.running = True
            again = None
            try:
                counts = run(self.cfg)
                if counts.get("filed") and self._after:
                    self._after()
                if counts.get("waiting") and counts != last:
                    again = SETTLE + 2
                last = counts
            except Exception:
                log.exception("Working through the inbox failed")
            finally:
                self.running = False


# ---------- the Inbox page ----------

SECTIONS = {"need": ("need", "lookup", "failed"), "same": ("same",), "copy": ("copy",), "notbook": ("notbook",),
            "cantopen": ("cantopen",)}
PAGE = 50
WITH_COVERS = {"epub", "pdf", "cbz", "cbr", "cb7"}   # the kinds Loft reads a cover from


def listing(cfg: Config, section: str, page: int = 1) -> dict:
    """One page of a section of the Inbox page, oldest first."""
    if section not in SECTIONS:
        raise ValueError("No such section")
    states = SECTIONS[section]
    marks = ",".join("?" * len(states))
    page = max(1, page)
    with session(cfg.db_path) as con:
        total = con.execute(f"SELECT COUNT(*) FROM inbox WHERE state IN ({marks})", states).fetchone()[0]
        rows = con.execute(f"SELECT i.*, b.title AS same_title FROM inbox i LEFT JOIN books b ON b.id = i.same_book "
                           f"WHERE i.state IN ({marks}) ORDER BY i.mtime, i.id LIMIT ? OFFSET ?",
                           (*states, PAGE, (page - 1) * PAGE)).fetchall()
    items = [{"id": r["id"], "name": Path(r["path"]).name, "state": r["state"], "fmt": r["fmt"] or "",
              "reason": r["reason"], "guess": json.loads(r["guess"] or "{}"), "hints": json.loads(r["hints"] or "{}"),
              "same_book": {"id": r["same_book"], "title": r["same_title"]} if r["same_title"] is not None else None,
              "has_cover": (r["fmt"] or "") in WITH_COVERS and r["state"] not in ("notbook", "cantopen")}
             for r in rows]
    says = covertext.said_of(cfg, [r["path"] for r in rows])
    for item, r in zip(items, rows):
        item["cover_text"] = says.get(r["path"], "")
    return {"summary": summary(cfg), "items": items, "page": page, "pages": max(1, -(-total // PAGE))}


def cover_image(cfg: Config, row_id: int, width: int = 240) -> bytes | None:
    """A JPEG of the file's own cover (a comic's first page), this wide; None when it has none."""
    import io

    from PIL import Image
    r = _row(cfg, row_id)
    if not r["fmt"]:
        return None
    try:
        image = extract_cover(Path(r["path"]), r["fmt"])
        if not image:
            return None
        img = Image.open(io.BytesIO(image))
        img.load()
        img = img.convert("RGB")
    except Exception:
        return None
    w = max(40, min(width, 600))
    img = img.resize((w, max(1, round(img.height * w / img.width))), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    img.save(out, "JPEG", quality=82)
    return out.getvalue()


def delete(cfg: Config, row_id: int) -> str:
    """Remove an inbox file from the disk (and its row). Returns its name."""
    r = _row(cfg, row_id)
    path = Path(r["path"])
    try:
        path.unlink(missing_ok=True)
    except OSError as e:
        raise ValueError(f"Couldn’t delete it: {_why(e)}") from None
    with session(cfg.db_path) as con:
        con.execute("DELETE FROM inbox WHERE id = ?", (row_id,))
    return path.name
