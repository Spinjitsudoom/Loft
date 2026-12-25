"""The inbox: a folder for batches of books (a torrent's worth, often named by hashes). Loft works out
what each file is, files the ones it's sure of into the upload folder under tidy names, sets copies
aside, and lists the rest on the Inbox page for an admin to identify.

Only files in the inbox are ever moved, and only into the upload folder. Nothing is deleted except
by an admin on the Inbox page.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import autofill, comicmeta, libsettings, lookups
from .comicmeta import Hints
from .config import Config
from .editing import FIELDS
from .filemeta import FileMeta, read_file_meta
from .openlibrary import LookupFailed
from .sniff import is_hash

log = logging.getLogger(__name__)

COMICS = {"cbz", "cbr", "cb7"}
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
    if parent != inbox and parent.is_relative_to(inbox) and _usable_name(parent.name):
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


def _book(cfg: Config, path: Path, fmt: str, inbox: Path) -> Identity:
    meta = read_file_meta(path, fmt)
    mine = _details(meta)
    if _good_title(meta.title, path) and meta.authors and not meta.title_from_name:
        return Identity("sure", False, mine)
    if not _online(cfg):
        return Identity("need", False, mine, reason="No title and author inside")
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
        return Identity("need", False, mine, reason=str(e))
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
    dbs = autofill.comic_sources_set(cfg) if _online(cfg) else []
    if not parsed or not dbs:
        return Identity("need", True, guess, hints, reason)
    if any(m.limited() for m in dbs):
        return Identity("lookup", True, guess, hints, reason)
    failed: list[str] = []
    try:
        cands = lookups.search(cfg, title=guess["title"], comic=True, hints=hints, failed=failed)
    except LookupFailed:
        return Identity("lookup", True, guess, hints, reason)
    sure = [c for c in cands if c.get("source") in lookups.COMIC_SOURCES and autofill.comic_sure(guess["title"], hints, c)]
    if len({(c["series"].casefold(), c.get("series_index"), c.get("cover_year")) for c in sure}) == 1:
        return Identity("sure", True, _from_match(sure[0]), hints, match=sure[0])
    if any(n in lookups.COMIC_SOURCES for n in failed) or any(m.limited() for m in dbs):
        return Identity("lookup", True, guess, hints, reason)
    return Identity("need", True, guess, hints, reason)


def identify(cfg: Config, path: Path, fmt: str, inbox: Path) -> Identity:
    """What book the file is, and whether Loft is sure enough to file it."""
    if fmt in COMICS:
        return _comic(cfg, path, inbox)
    return _book(cfg, path, fmt, inbox)
