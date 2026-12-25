"""Matching a comic by its cover.

Comic Vine and Metron have a picture of every issue's cover. Loft compares a comic's own cover with
the covers of the issues a search found, by a 64-bit difference hash ("fingerprint"): resized,
re-compressed and bordered scans of one cover stay close; different covers are far apart. The
comparison only checks candidates found some other way; it never searches by picture.
"""
from __future__ import annotations

import io
import re
import statistics
import threading
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image, ImageOps

from .config import Config
from .db import session
from .openlibrary import USER_AGENT

MATCH = 12       # this close or closer: the same cover (tuned on real covers: crops and re-scans reach 12)
DIFFERS = 22     # this far or further: clearly a different cover
MOST = 6         # candidates compared per comic
GAP = 4          # two matches: the closest wins only if it's this much closer than the next
TEXT_MATCH = 8   # a search from cover text alone needs this close (real neighbouring issues came 13 apart)
PLAIN = 6        # a picture whose small version varies less than this has nothing to compare
PLACEHOLDER = re.compile(r"blank|not[-_]?found|not[-_]?available|no[-_]?image|placeholder", re.I)
MAX_PICTURE = 2 * 1024 * 1024
MAX_COVER = 30 * 1024 * 1024
TIMEOUT = 10
HOSTS = ("comicvine.gamespot.com", "metron.cloud", "static.metron.cloud")
COMIC_SOURCES = ("Comic Vine", "Metron")

_clock_lock = threading.Lock()
_last_fetch: dict[str, float] = {}


def file_cover(path: Path) -> bytes | None:
    """The cover picture of a comic file, or None (no usable cover, or the file can't be read)."""
    from . import comics
    try:
        name = comics.cover_page(path)
        if name is None:
            return None
        data = comics.read_member(path, name)
    except Exception:
        return None
    return data if 0 < len(data) <= MAX_COVER else None


def _trim(im: Image.Image) -> Image.Image:
    """Cut plain margins (white or black scan borders), at most 15% from each side."""
    w, h = im.size
    px = im.load()

    def plain(values) -> bool:
        values = list(values)
        return max(values) - min(values) < 12

    left, right, top, bottom = 0, w - 1, 0, h - 1
    while left < w * 0.15 and plain(px[left, y] for y in range(0, h, 4)):
        left += 1
    while w - 1 - right < w * 0.15 and right > left and plain(px[right, y] for y in range(0, h, 4)):
        right -= 1
    while top < h * 0.15 and plain(px[x, top] for x in range(0, w, 4)):
        top += 1
    while h - 1 - bottom < h * 0.15 and bottom > top and plain(px[x, bottom] for x in range(0, w, 4)):
        bottom -= 1
    return im.crop((left, top, right + 1, bottom + 1))


def fingerprint(image: bytes) -> int | None:
    """A 64-bit difference hash of a picture; None if it isn't one."""
    try:
        with Image.open(io.BytesIO(image)) as im:
            im = ImageOps.exif_transpose(im).convert("L")
            im.thumbnail((400, 400))
            small = _trim(im).resize((9, 8), Image.Resampling.LANCZOS)
    except Exception:
        return None
    px = small.tobytes()
    if statistics.pstdev(px) < PLAIN:
        return None              # a blank page or a plain "no picture" placeholder
    bits = 0
    for row in range(8):
        for col in range(8):
            bits = (bits << 1) | (px[row * 9 + col] > px[row * 9 + col + 1])
    return bits


def distance(a: int, b: int) -> int:
    return bin((a ^ b) & (2 ** 64 - 1)).count("1")


def _allowed(url: str) -> bool:
    parts = urlsplit(url or "")
    return parts.scheme == "https" and (parts.hostname or "").lower() in HOSTS


def _placeholder(url: str) -> bool:
    """Comic Vine's and Metron's stand-in pictures for issues with no cover art."""
    return bool(PLACEHOLDER.search(urlsplit(url or "").path.rsplit("/", 1)[-1]))


def _fetch(url: str) -> bytes:
    """A cover picture from Comic Vine or Metron: https, their hosts only, at most 2 MB, at most one
    download a second per host."""
    if not _allowed(url):
        raise ValueError("Not a Comic Vine or Metron picture")
    host = (urlsplit(url).hostname or "").lower()
    with _clock_lock:
        wait = _last_fetch.get(host, 0) + 1 - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_fetch[host] = time.monotonic()
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        if not _allowed(r.geturl()):
            raise ValueError("The picture moved somewhere else")
        data = r.read(MAX_PICTURE + 1)
    if len(data) > MAX_PICTURE:
        raise ValueError("Picture too big")
    return data


def _signed(n: int) -> int:
    return n - 2 ** 64 if n >= 2 ** 63 else n


def _print_of(cfg: Config, url: str) -> int | None:
    with session(cfg.db_path) as con:
        row = con.execute("SELECT print FROM cover_prints WHERE url = ?", (url,)).fetchone()
    if row is not None:
        return row["print"] & (2 ** 64 - 1)
    if not _allowed(url) or _placeholder(url):
        return None
    try:
        found = fingerprint(_fetch(url))
    except Exception:
        return None
    if found is None:
        return None
    with session(cfg.db_path) as con:
        con.execute("INSERT OR REPLACE INTO cover_prints(url, print, fetched_at) VALUES (?, ?, ?)",
                    (url, _signed(found), time.time()))
    return found


def _issue(c: dict) -> tuple:
    return ((c.get("series") or c.get("title") or "").casefold(), c.get("series_index"), c.get("cover_year"))


def compare(cfg: Config, cover: bytes | None, cands: list[dict], budget: float | None = None,
            into: dict | None = None) -> dict[int, int]:
    """How far each comic candidate's cover is from this cover: {index in cands: distance}. Only Comic
    Vine and Metron candidates with a picture, the first MOST different issues; a candidate whose picture
    couldn't be had is left out. With a budget (seconds), no download starts once it's spent. With into,
    each distance is put there as soon as it's known (for a caller that stops waiting)."""
    out: dict[int, int] = {} if into is None else into
    mine = fingerprint(cover) if cover else None
    if mine is None:
        return out
    started = time.monotonic()
    seen: dict[tuple, int | None] = {}
    for i, c in enumerate(cands):
        if c.get("source") not in COMIC_SOURCES or not c.get("thumb_url"):
            continue
        key = _issue(c)
        if key in seen:
            continue
        if len(seen) >= MOST:
            break
        if budget is not None and time.monotonic() - started >= budget:
            break
        theirs = _print_of(cfg, c["thumb_url"])
        seen[key] = theirs
        if theirs is not None:
            out[i] = distance(mine, theirs)
    return out


def _label(c: dict) -> str:
    n = c.get("series_index")
    n = (str(n)[:-2] if str(n).endswith(".0") else str(n)) if n is not None else ""
    return f"{c.get('series') or c.get('title') or 'that issue'}{f' #{n}' if n else ''}"


def pick(cfg: Config, cover: bytes | None, cands: list[dict], sure: list[dict],
         match: int = MATCH) -> tuple[dict | None, str]:
    """The candidate this comic is, or None, with a reason for the owner ("" when there's nothing to say).
    One cover match decides, unless the comic's name points at a different issue; a name-sure issue whose
    cover clearly differs doesn't count; with no comparison, exactly one name-sure issue decides, as
    before. A search from cover text alone passes match=TEXT_MATCH."""
    dist = compare(cfg, cover, cands)
    issues = {_issue(c) for c in sure}
    matches = sorted(((d, i) for i, d in dist.items() if d <= match))
    if matches:
        if len(matches) > 1 and matches[0][0] + GAP > matches[1][0]:
            return None, "More than one cover matches"
        found = cands[matches[0][1]]
        if len(issues) == 1 and _issue(found) not in issues:
            return None, f"Its cover matches {_label(found)}, but its name says {_label(sure[0])}"
        return found, ""
    if len(issues) != 1:
        return None, ""
    chosen = sure[0]
    for i, c in enumerate(cands):
        if c is chosen and dist.get(i, 0) >= DIFFERS:
            return None, f"Its cover doesn’t match {_label(chosen)}"
    return chosen, ""
