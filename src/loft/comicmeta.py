"""What a comic file says about itself: the ComicInfo.xml inside it (the ComicRack format that tagging
tools write), and its file name when that follows a common pattern.

Both give details for the book and hints for looking it up (series, number, year, month, publisher),
so a lookup can find the right issue of a long-running series. Never raises: a damaged archive or a
malformed ComicInfo.xml just leaves the file name.
"""

from __future__ import annotations

import logging
import posixpath
import re
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree as ET

from . import comics
from .filemeta import FileMeta, clean_title, title_from_filename, valid_isbn

log = logging.getLogger(__name__)

FORMATS = {"cbz", "cbr", "cb7"}
MAX_INFO = 1024 * 1024
MAX_TAGS = 8
MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
# "The Wonderful Adventures of Pinocchio -- Four Color, Volume 2, 1962 mar -- Dell"
LIBRARY_NAME = re.compile(r"^(?P<title>.+?) -- (?P<series>.+?), Volume (?P<vol>\d+), (?P<year>\d{4})"
                          r"(?: (?P<mon>[a-z]{3})[a-z]*)? -- (?P<pub>.+)$", re.I)
# "Templars 004 (2016) (digital) (Group)", "Saga #12 (2013)", "X-Men v2 012 (1992)"
SCENE_NAME = re.compile(r"^(?P<series>.+?)(?: v(?P<vol>\d+))? #?(?P<num>\d{1,4}(?:\.\d+)?) \((?P<year>\d{4})\)", re.I)


STOPWORDS = {"a", "an", "the", "and", "of", "in", "on", "to", "for", "de", "la", "le", "el", "der", "die", "das",
             "walt", "disney", "disneys", "s"}


def words(text: str) -> set[str]:
    """The words that tell titles apart ("Walt Disney's" and articles don't)."""
    t = re.sub(r"['’]s\b", "", (text or "").casefold())
    return {w for w in re.findall(r"[^\W_]+", t) if w not in STOPWORDS and len(w) > 1}


@dataclass
class Hints:
    series: str = ""
    number: str = ""
    year: int | None = None
    month: int | None = None
    publisher: str = ""
    volume: int | None = None


def _number(text: str) -> str:
    """"004" is 4, "12.5" stays."""
    t = text.strip()
    if re.fullmatch(r"\d+", t):
        return str(int(t))
    return t


def _index(number: str) -> float | None:
    try:
        return float(number) if number else None
    except ValueError:
        return None


def _date(year: int | None, month: int | None, day: int | None = None) -> str:
    if not year:
        return ""
    if not month or not 1 <= month <= 12:
        return f"{year:04d}"
    if not day or not 1 <= day <= 31:
        return f"{year:04d}-{month:02d}"
    return f"{year:04d}-{month:02d}-{day:02d}"


def _int(text: str | None) -> int | None:
    try:
        return int((text or "").strip())
    except ValueError:
        return None


def _names(text: str) -> list[str]:
    return [n.strip() for n in (text or "").split(",") if n.strip()]


def _comicinfo(path: Path) -> tuple[FileMeta, Hints] | None:
    try:
        name = next((n for n in comics.member_names(path) if posixpath.basename(n).casefold() == "comicinfo.xml"), None)
        if not name:
            return None
        data = comics.read_member(path, name)
    except Exception as e:  # damaged archives are the scan's problem, not ours
        log.info("Couldn't read ComicInfo.xml in %s: %s", path, e)
        return None
    if len(data) > MAX_INFO or b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        return None
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return None
    get = lambda tag: (root.findtext(tag) or "").strip()  # noqa: E731
    series, number = get("Series"), _number(get("Number"))
    year, month = _int(get("Year")), _int(get("Month"))
    people = _names(get("Writer")) + _names(get("Penciller"))
    if not people:
        people = _names(get("Artist"))
    title = clean_title(get("Title")) or (f"{series} #{number}" if series and number else series)
    meta = FileMeta(
        title=title, authors=list(dict.fromkeys(people)), description=get("Summary"),
        language=get("LanguageISO"), published=_date(year, month, _int(get("Day"))), publisher=get("Publisher"),
        series=series, series_index=_index(number), isbn=valid_isbn(get("GTIN")), tags=_names(get("Genre"))[:MAX_TAGS])
    return meta, Hints(series, number, year, month if month and 1 <= month <= 12 else None, meta.publisher,
                       _int(get("Volume")))


def _from_name(path: Path) -> tuple[FileMeta, Hints]:
    stem = path.stem
    m = LIBRARY_NAME.match(stem)
    if m:
        year, month = int(m["year"]), MONTHS.get((m["mon"] or "").lower())
        meta = FileMeta(title=m["title"].strip(), series=m["series"].strip(), publisher=m["pub"].strip(),
                        published=_date(year, month))
        return meta, Hints(meta.series, "", year, month, meta.publisher, int(m["vol"]))
    m = SCENE_NAME.match(stem.replace("_", " "))
    if m:
        series, number, year = m["series"].strip(), _number(m["num"]), int(m["year"])
        meta = FileMeta(title=f"{series} #{number}", series=series, series_index=_index(number), published=_date(year, None))
        return meta, Hints(series, number, year, None, "", _int(m["vol"]))
    return FileMeta(title=title_from_filename(path), title_from_name=True), Hints()


def read(path: Path) -> tuple[FileMeta, Hints]:
    """The comic's details and lookup hints: ComicInfo.xml first, the file name filling what's empty."""
    named, named_hints = _from_name(path)
    found = _comicinfo(path)
    if not found:
        return named, named_hints
    meta, hints = found
    for f in ("title", "series", "publisher", "published"):
        if not getattr(meta, f):
            setattr(meta, f, getattr(named, f))
    if meta.series_index is None:
        meta.series_index = named.series_index
    for f in ("series", "number", "year", "month", "publisher", "volume"):
        if not getattr(hints, f):
            setattr(hints, f, getattr(named_hints, f))
    if not meta.title:
        meta.title, meta.title_from_name = named.title, named.title_from_name
    return meta, hints


def hints(path: Path) -> Hints:
    return read(path)[1]


def book_hints(cfg, book_id: int, *, file: bool = True, stored: bool = True) -> Hints:
    """A comic book's hints: what its file says, then its stored details filling what's empty.
    `file` or `stored` False leaves that part out."""
    from .db import session
    with session(cfg.db_path) as con:
        row = con.execute("SELECT series, series_index, publisher, published FROM books WHERE id = ?", (book_id,)).fetchone()
        f = con.execute("SELECT path FROM book_files WHERE book_id = ? AND format IN ('cbz', 'cbr', 'cb7') "
                        "ORDER BY id LIMIT 1", (book_id,)).fetchone()
    if row is None or f is None:
        return Hints()
    h = hints(Path(f["path"])) if file and Path(f["path"]).is_file() else Hints()
    if not stored:
        return h
    stored_year = re.match(r"(\d{4})(?:-(\d{2}))?", row["published"] or "")
    if not h.series:
        h.series = row["series"] or ""
    if not h.number and row["series_index"] is not None:
        n = row["series_index"]
        h.number = str(int(n)) if float(n).is_integer() else str(n)
    if not h.publisher:
        h.publisher = row["publisher"] or ""
    if not h.year and stored_year:
        h.year = int(stored_year[1])
        h.month = int(stored_year[2]) if stored_year[2] else None
    return h
