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


# ---------- loose names: scene names, archive folders and page names (the inbox) ----------

BRACKETS = re.compile(r"\s*[\(\[]([^\)\]]*)[\)\]]")
YEAR = r"(19\d\d|20\d\d)"
DATE = re.compile(rf"\b{YEAR}(?:-(\d{{1,2}}))?(?:-(\d{{1,2}}))?\b")
PUBLISHER_MONTH = re.compile(rf"^\s*(?P<pub>[^-]+?)\s+-\s+(?P<mon>[A-Za-z]{{3}})[a-z]*\.?\s+{YEAR}\s*$")
MONTH_YEAR = re.compile(rf"\b(?P<mon>[A-Za-z]{{3}})[a-z]*\.?\s+{YEAR}\b")
TRAILING_DATE = re.compile(rf"\s+(?:(?P<mon>[A-Za-z]{{3}})[a-z]*\.?\s+)?(?P<year>{YEAR[1:-1]})$")
TRAILING_YEAR = re.compile(rf"\s+(?P<mon>)(?P<year>{YEAR[1:-1]})$")
VOLUME = re.compile(r"(?:\s+|(?<=\s))(?:vol\.?|v)\s*(\d{1,3})\b", re.I)
NUMBER = re.compile(r"(?:\s+|(?<=[^\W\d_])[-_])#?(\d{1,4}(?:\.\d+)?)$")
CHAPTER = re.compile(r"\s+c(?:h(?:apter)?)?\.?\s*(\d{1,4}(?:\.\d+)?)\b", re.I)
MIDDLE_NUMBER = re.compile(r"\s+#?(\d{1,4}(?:\.\d+)?)\s+(?=[^\W\d_])")
HASHLIKE = re.compile(r"^[0-9a-f]{32}$", re.I)


def _year(text: str) -> int | None:
    import datetime
    y = int(text)
    return y if 1900 <= y <= datetime.date.today().year + 1 else None


OF_COUNT = re.compile(r"\b(\d{1,4})\s+of\s+\d{1,4}\b", re.I)


def parse_name(text: str) -> tuple[FileMeta, Hints] | None:
    """A comic's series, number, year, month, publisher and volume from a loose name ("Valor 003
    (EC - Aug 1955) (no ibc)", "Valiant 053 [1963-10-05]", "Uncanny X-Men 142 (2)"). None when no
    series can be read (only digits, or a hash). A bracketed "(2)" is a copy marker, never a number."""
    s = " ".join((text or "").replace("_", " ").split())
    if not s or HASHLIKE.match(s):
        return None
    s = OF_COUNT.sub(r"\1", s)   # "Secret Wars 01 of 09": issue 1 of a run of 9
    year = month = None
    publisher = ""
    for group in BRACKETS.findall(s):
        g = group.strip()
        if re.fullmatch(r"\d{1,2}", g):
            continue  # "(2)": a copy
        pm = PUBLISHER_MONTH.match(g)
        if pm and year is None and _year(pm[3]):
            publisher, month, year = pm["pub"].strip(), MONTHS.get(pm["mon"].lower()), _year(pm[3])
            continue
        d = DATE.search(g)
        if d and year is None and _year(d[1]):
            year = _year(d[1])
            mm = MONTH_YEAR.search(g)
            month = int(d[2]) if d[2] and 1 <= int(d[2]) <= 12 else MONTHS.get(mm["mon"].lower()) if mm else None
    base = BRACKETS.sub("", s).strip(" -_:")
    td = TRAILING_DATE.search(base)
    if td and td["mon"] and td["mon"].lower() not in MONTHS:
        td = TRAILING_YEAR.search(base)   # "Valiant Annual 1972": "Ann" isn't a month
    if td and _year(td["year"]):
        if year is None:
            year, month = _year(td["year"]), MONTHS.get((td["mon"] or "").lower())
        base = base[:td.start()].strip(" -_:")
    volume = None
    v = VOLUME.search(base)
    if v:
        volume = int(v[1])
        base = (base[:v.start()] + base[v.end():]).strip(" -_:")
    number = ""
    chapter = CHAPTER.search(base)
    n = NUMBER.search(base)
    mid = MIDDLE_NUMBER.search(base)
    if chapter:   # manga: "Vagabond v11 c100 - The Real Thing"
        number, base = _number(chapter[1]), base[:chapter.start()].strip(" -_:")
    elif n:
        number, base = _number(n[1]), base[:n.start()].strip(" -_:")
    elif mid and not (len(mid[1]) == 4 and _year(mid[1])):   # "U.S.Avengers 002 David Nakayama Variant"
        number, base = _number(mid[1]), base[:mid.start()].strip(" -_:")
    series = base.strip()
    if not series or not re.search(r"[^\W\d_]", series) or HASHLIKE.match(series):
        return None
    meta = FileMeta(title=f"{series} #{number}" if number else series, series=series,
                    series_index=_index(number), published=_date(year, month), publisher=publisher)
    return meta, Hints(series, number, year, month, publisher, volume)


def name_sure(h: Hints) -> bool:
    """A name that says the series, the number and the year is enough to file a comic by."""
    # A four-digit number may be part of the series ("Spider-Man 2099"): a database or the owner decides.
    return bool(h.series and h.number and h.year) and float(h.number) < 1000


def inner_name(path: Path) -> str:
    """The name a comic archive gives itself inside: its single top folder, else the name its page files
    share ("Valiant 053 [1963-10-05] - 01.jpg" gives "Valiant 053 [1963-10-05]"). "" when it only
    numbers its pages, or can't be read."""
    try:
        names = [n for n in comics.member_names(path) if "__macosx" not in n.lower()]
    except Exception:
        return ""
    files = [n.replace("\\", "/") for n in names if not posixpath.basename(n).startswith(".")]
    tops = {n.split("/", 1)[0] for n in files}
    if files and len(tops) == 1 and all("/" in n for n in files):
        top = tops.pop().strip()
        if re.search(r"[^\W\d_]", top) and not HASHLIKE.match(top):
            return top
    stems = sorted(posixpath.splitext(posixpath.basename(n))[0] for n in files if comics._is_page(n))
    if not stems:
        return ""
    first, last = stems[0], stems[-1]
    i = 0
    while i < min(len(first), len(last)) and first[i] == last[i]:
        i += 1
    shared = first[:i] if len(stems) > 1 else re.sub(r"[\s_-]*\d+$", "", first)
    shared = re.sub(r"\d+$", "", shared) if len(stems) > 1 and i < len(first) and first[i:i + 1].isdigit() else shared
    shared = shared.strip(" -_.")
    return shared if re.search(r"[^\W\d_]", shared) else ""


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
