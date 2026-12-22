"""Audiobooks from LibriVox: free public-domain recordings, played straight from archive.org.

Searching goes to archive.org, where LibriVox keeps every recording: its search finds words anywhere
in titles and authors, most listened first (LibriVox's own API only matches whole titles). The first
time someone opens a recording, Loft keeps it as a book (source 'librivox', its archive.org item as
source_id) with its chapters in audio_tracks, its cover stored like any other, and LibriVox's summary
and readers when LibriVox's API can be asked. The audio itself is never stored or passed through:
the player plays each chapter's archive.org address.

Only the words searched for and the recording's id are sent, and nothing while online lookups are off
in Library settings.
"""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.request
from urllib.parse import quote, urlencode

from .calibre import html_to_text
from .config import Config
from .covers import spine_colours, store_cover
from .db import session
from .openlibrary import USER_AGENT, LookupFailed, _allowed
from .scanner import sort_title

SEARCH = "https://archive.org/advancedsearch.php"
METADATA = "https://archive.org/metadata/"
DOWNLOAD = "https://archive.org/download/"
LIBRIVOX_API = "https://librivox.org/api/feed/audiobooks/"
COLLECTION = "librivoxaudio"
MP3 = "64Kbps MP3"
PAGE = 20
MAX_WORDS = 8
TIMEOUT = 15
MAX_JSON = 8 * 1024 * 1024
MAX_COVER = 10 * 1024 * 1024
CACHE_FOR = 24 * 3600
ITEM = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
WORD = re.compile(r"[^\W_]+(?:'[^\W_]+)*")
REARRANGED = "librivox_chapters_ordered"   # meta: kept recordings put in order (see rearrange_kept)
SHIFT = 1_000_000                          # chapter numbers moved out of the way while renumbering
NUMBERED = re.compile(r"^\s*\d+\s*[-–.:]\s*")   # "01 - There is No One Left": the player numbers chapters itself
ARTICLE = re.compile(r"^(the|a|an)\s+", re.I)
LANGUAGES = {"eng": "English", "fre": "French", "fra": "French", "ger": "German", "deu": "German", "spa": "Spanish",
             "ita": "Italian", "dut": "Dutch", "nld": "Dutch", "por": "Portuguese", "rus": "Russian", "lat": "Latin",
             "chi": "Chinese", "zho": "Chinese", "jpn": "Japanese", "pol": "Polish", "swe": "Swedish",
             "fin": "Finnish", "gre": "Greek", "ell": "Greek", "heb": "Hebrew", "dan": "Danish", "nor": "Norwegian",
             "hun": "Hungarian", "cze": "Czech", "ces": "Czech", "tur": "Turkish", "ara": "Arabic", "eo": "Esperanto",
             "epo": "Esperanto"}
FAILED = "LibriVox didn’t answer; try again in a moment"
# The languages the Listen page offers to narrow a search to, with how archive.org may name them.
SEARCH_LANGUAGES = {"English": ("eng",), "German": ("ger", "deu"), "Spanish": ("spa",), "French": ("fre", "fra"),
                    "Dutch": ("dut", "nld"), "Italian": ("ita",), "Portuguese": ("por",), "Latin": ("lat",)}

_cache: dict[tuple[str, int, str], tuple[float, dict]] = {}
_cache_lock = threading.Lock()


def _get(url: str, limit: int) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("response too big")
    return data


def _json(url: str) -> dict:
    try:
        value = json.loads(_get(url, MAX_JSON))
    except Exception as e:
        raise LookupFailed(FAILED) from e
    if not isinstance(value, dict):
        raise LookupFailed(FAILED)
    return value


def _one(value) -> str:
    """archive.org gives a field as a string or a list of them."""
    if isinstance(value, list):
        value = next((v for v in value if isinstance(v, str) and v.strip()), "")
    return value.strip() if isinstance(value, str) else ""


def _many(value) -> list[str]:
    items = value if isinstance(value, list) else [value]
    out = []
    for v in items:
        if isinstance(v, str):
            out += [part.strip() for part in v.split(";") if part.strip()]
    return out


def _seconds(value) -> float | None:
    """Seconds from "1:02:03", "13:28" or "61.5"."""
    text = _one(value) if not isinstance(value, (int, float)) else str(value)
    try:
        total = 0.0
        for part in text.split(":"):
            total = total * 60 + float(part)
    except ValueError:
        return None
    return total if total >= 0 and total == total and total != float("inf") else None


def _language(value) -> str:
    code = _one(value)
    return LANGUAGES.get(code.casefold(), code)


def _kept(con, item: str) -> int | None:
    row = con.execute("SELECT id FROM books WHERE source = 'librivox' AND source_id = ?", (item,)).fetchone()
    return row[0] if row else None


def search(cfg: Config, q: str, page: int = 1, lang: str = "") -> dict:
    """LibriVox recordings with these words in the title or author, the most listened first (with no
    words: the most listened of all), in one language if asked. {"results", "page", "more", "total"};
    results say which are kept already."""
    _allowed(cfg)
    if lang and lang not in SEARCH_LANGUAGES:
        raise ValueError(f"LibriVox can be searched in: {', '.join(SEARCH_LANGUAGES)}")
    words = WORD.findall(q or "")[:MAX_WORDS]
    page = max(1, min(int(page), 500))
    key = (" ".join(w.casefold() for w in words), page, lang)
    with _cache_lock:
        hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_FOR:
        found = hit[1]
    else:
        query = f"collection:{COLLECTION}"
        if words:   # each word in the title or the author; lowercase, so none is read as AND, OR or NOT
            query += " AND " + " AND ".join(f"(title:{w} OR creator:{w})" for w in (w.casefold() for w in words))
        if lang:
            query += f" AND language:({' OR '.join((*SEARCH_LANGUAGES[lang], lang))})"
        url = SEARCH + "?" + urlencode([("q", query), *[("fl[]", f) for f in ("identifier", "title", "creator",
                                        "runtime", "language")], ("sort[]", "downloads desc"), ("rows", PAGE),
                                        ("page", page), ("output", "json")])
        answer = _json(url).get("response")
        if not isinstance(answer, dict) or not isinstance(answer.get("docs"), list):
            raise LookupFailed(FAILED)
        results = []
        for doc in answer["docs"]:
            item = _one(doc.get("identifier")) if isinstance(doc, dict) else ""
            if not ITEM.match(item):
                continue
            results.append({"item": item, "title": _one(doc.get("title")) or item, "authors": _many(doc.get("creator")),
                            "seconds": _seconds(doc.get("runtime")), "language": _language(doc.get("language"))})
        total = answer.get("numFound") if isinstance(answer.get("numFound"), int) else 0
        found = {"results": results, "page": page, "more": page * PAGE < total, "total": total}
        with _cache_lock:
            _cache[key] = (time.time(), found)
    with session(cfg.db_path) as con:
        return {**found, "results": [{**r, "book_id": _kept(con, r["item"])} for r in found["results"]]}


def _fetch_item(cfg: Config, item: str) -> dict:
    """What archive.org knows about one recording: its details, chapters and cover file."""
    data = _json(METADATA + item)
    meta = data.get("metadata")
    files = data.get("files")
    if not isinstance(meta, dict) or COLLECTION not in _many(meta.get("collection")):
        raise ValueError("That isn’t a LibriVox recording")
    files = [f for f in files if isinstance(f, dict) and isinstance(f.get("name"), str)] if isinstance(files, list) else []

    tracks = []
    for f in _in_order([f for f in files if f.get("format") == MP3]):
        # archive.org keeps some titles with their quotes escaped (\'Might I have a Bit of Earth?\')
        title = NUMBERED.sub("", _one(f.get("title")).replace("\\'", "'").replace('\\"', '"')) or f["name"].rsplit(".", 1)[0]
        tracks.append({"title": title[:300], "seconds": _seconds(f.get("length")) or 0.0,
                       "url": DOWNLOAD + item + "/" + quote(f["name"])})
    if not tracks:
        raise LookupFailed("That recording has no chapters to play")
    covers = [f for f in files if f.get("format") == "JPEG"]
    cover = max(covers, key=lambda f: int(_one(f.get("size")) or 0) if _one(f.get("size")).isdigit() else 0) if covers else None
    description = meta.get("description")
    description = "\n\n".join(_many(description) if isinstance(description, list) else [_one(description)])
    return {"title": _one(meta.get("title"))[:500] or item, "authors": _many(meta.get("creator"))[:20],
            "language": _language(meta.get("language")), "description": html_to_text(description),
            "tracks": tracks, "cover": DOWNLOAD + item + "/" + quote(cover["name"]) if cover else None}


def _in_order(files: list[dict]) -> list[dict]:
    """The chapter files in order: by track number when every file has its own; else by file name, its
    numbers read as numbers (LibriVox names them dracula_01_stoker…, and archive.org often numbers only
    a few: Dracula's chapter 26 alone says "26/27")."""
    numbers = [re.match(r"\d+", _one(f.get("track"))) for f in files]
    if all(numbers) and len({int(m.group()) for m in numbers}) == len(files):
        return [f for _, f in sorted(zip((int(m.group()) for m in numbers), files), key=lambda p: p[0])]
    return sorted(files, key=lambda f: _natural(f["name"]))


def _natural(name: str) -> list:
    """A sort key reading the numbers in a name as numbers: ch_2 before ch_10."""
    return [int(part) if i % 2 else part for i, part in enumerate(re.split(r"(\d+)", name.casefold()))]


def rearrange_kept(cfg: Config) -> None:
    """Puts in order the chapters of recordings kept before Loft ordered them as _in_order does, once:
    everyone's place moves with its chapter. Asks archive.org again for each; if it can't be asked
    (offline, lookups off), it's tried at the next start."""
    with session(cfg.db_path) as con:
        if con.execute("SELECT 1 FROM meta WHERE key = ?", (REARRANGED,)).fetchone():
            return
        books = [(r["id"], r["source_id"]) for r in con.execute("SELECT id, source_id FROM books WHERE source = 'librivox'")]
    for book_id, item in books:
        try:
            _allowed(cfg)
            found = _fetch_item(cfg, item)
        except Exception:
            return
        _, readers = _from_librivox(item, found["title"])
        _reorder(cfg, book_id, [t["url"] for t in found["tracks"]], readers)
    with session(cfg.db_path) as con:
        con.execute("INSERT OR REPLACE INTO meta(key, value) VALUES (?, '1')", (REARRANGED,))


def _reorder(cfg: Config, book_id: int, urls: list[str], readers: dict[int, list[str]]) -> None:
    """Numbers a kept recording's chapters in the order of these files, moves places with them, and gives
    each chapter its readers by its right number (when LibriVox could say)."""
    rank = {u: i for i, u in enumerate(urls)}
    with session(cfg.db_path) as con:
        rows = con.execute("SELECT number, url, seconds FROM audio_tracks WHERE book_id = ? ORDER BY number",
                           (book_id,)).fetchall()
        ordered = sorted(rows, key=lambda r: (rank.get(r["url"], len(urls)), r["number"]))
        moved = {r["number"]: n for n, r in enumerate(ordered)}
        if all(old == new for old, new in moved.items()):
            return
        con.execute("UPDATE audio_tracks SET number = number + ? WHERE book_id = ?", (SHIFT, book_id))
        for old, new in moved.items():
            con.execute("UPDATE audio_tracks SET number = ? WHERE book_id = ? AND number = ?", (new, book_id, old + SHIFT))
            if readers:
                con.execute("UPDATE audio_tracks SET readers = ? WHERE book_id = ? AND number = ?",
                            (json.dumps(readers.get(new + 1, [])), book_id, new))
        lengths = [r["seconds"] for r in ordered]
        total = sum(lengths) or 1.0
        for p in con.execute("SELECT user_id, page, locator FROM progress WHERE book_id = ? AND file_id = 0",
                             (book_id,)).fetchall():
            try:
                spot = json.loads(p["locator"] or "{}")
                spot = spot if isinstance(spot, dict) else {}
            except ValueError:
                spot = {}
            new = moved.get(int(spot.get("track", p["page"])), p["page"])
            spot["track"] = new
            at = float(spot.get("seconds") or 0)
            con.execute("UPDATE progress SET page = ?, locator = ?, position = ? WHERE user_id = ? AND book_id = ? "
                        "AND file_id = 0", (new, json.dumps(spot), min(1.0, (sum(lengths[:new]) + at) / total),
                                            p["user_id"], book_id))


def _from_librivox(item: str, title: str) -> tuple[str, dict[int, list[str]]]:
    """LibriVox's summary and each chapter's readers ('' and {} when it can't say)."""
    try:
        query = urlencode({"title": ARTICLE.sub("", title), "format": "json", "extended": 1})
        books = json.loads(_get(LIBRIVOX_API + "?" + query, MAX_JSON)).get("books")
        book = next(b for b in books if isinstance(b, dict)
                    and str(b.get("url_iarchive", "")).rstrip("/").endswith("/" + item))
    except Exception:
        return "", {}
    readers: dict[int, list[str]] = {}
    for s in book.get("sections") or []:
        try:
            number = int(s.get("section_number"))
            readers[number] = [r["display_name"].strip() for r in s.get("readers") or []
                               if isinstance(r, dict) and isinstance(r.get("display_name"), str)][:10]
        except (TypeError, ValueError, AttributeError):
            continue
    summary = book.get("description")
    return (html_to_text(summary) if isinstance(summary, str) else ""), readers


def keep(cfg: Config, item: str) -> int:
    """The book for this recording, kept the first time anyone opens it."""
    if not ITEM.match(item or ""):
        raise ValueError("That isn’t a LibriVox recording")
    _allowed(cfg)
    with session(cfg.db_path) as con:
        kept = _kept(con, item)
    if kept:
        return kept
    found = _fetch_item(cfg, item)
    summary, readers = _from_librivox(item, found["title"])
    now = time.time()
    with session(cfg.db_path) as con:
        authors = found["authors"]
        added = con.execute(
            "INSERT INTO books(title, sort_title, authors, author_sort, description, language, added_at, updated_at, "
            "title_from_name, source, source_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, 'librivox', ?) "
            "ON CONFLICT(source, source_id) WHERE source != '' DO NOTHING",
            (found["title"], sort_title(found["title"]), json.dumps(authors), authors[0] if authors else "",
             summary or found["description"], found["language"], now, now, item))
        if not added.rowcount:   # someone else kept it meanwhile
            return _kept(con, item)
        book_id = added.lastrowid
        con.executemany("INSERT INTO audio_tracks(book_id, number, title, seconds, url, readers) VALUES (?,?,?,?,?,?)",
                        [(book_id, n, t["title"], t["seconds"], t["url"], json.dumps(readers.get(n + 1, [])))
                         for n, t in enumerate(found["tracks"])])
    if found["cover"]:
        try:
            colour = store_cover(cfg, book_id, _get(found["cover"], MAX_COVER))
            spine = spine_colours(cfg, book_id)
            with session(cfg.db_path) as con:
                con.execute("UPDATE books SET has_cover = 1, cover_color = ?, spine_colors = ?, updated_at = ? "
                            "WHERE id = ?", (colour, spine, time.time(), book_id))
        except Exception:
            pass   # the book is kept without a cover; Loft draws one from its title
    return book_id
