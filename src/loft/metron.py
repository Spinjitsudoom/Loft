"""Comic details from Metron (metron.cloud), an open comic database: series, number, date, writers
and artists, description and cover.

It needs the admin's own Metron account (free), saved in Library settings; Loft signs in with it
(HTTP Basic). Metron allows 20 requests a minute and 5,000 a day per account and says so with 429
and Retry-After, so Loft paces itself and leaves Metron alone while told to. Metron is asked by
series (and number, cover year and month, publisher): searching issues by their own title isn't
something its API offers, so with only a title, the title is tried as the series.
"""

from __future__ import annotations

import base64
import json
import re
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from urllib.parse import urlencode

from . import libsettings
from .calibre import html_to_text
from .comicmeta import Hints, words
from .config import Config
from .openlibrary import MAX_JSON, TIMEOUT, USER_AGENT, LookupFailed, _allowed

API = "https://metron.cloud/api"
PER_MINUTE = 20
DETAILS = 5
DAY = 86400
WRITERS = ("writer", "script", "plot", "story")
ARTISTS = ("penciller", "penciler", "artist")
FAILED = "Metron didn’t answer; try again in a moment, or fill the details in by hand"
REFUSED = "Metron refused the account saved in Library settings; check it there"
LIMITED = "Metron’s limit for this account is used up for now; try again later"


class KeyRefused(LookupFailed):
    pass


class Limited(LookupFailed):
    pass


_lock = threading.Lock()
_times: deque[float] = deque()
_limited_until = 0.0
_cache: dict[str, tuple[float, dict]] = {}


def key(cfg: Config) -> tuple[str, str]:
    return libsettings.metron_account(cfg)


def limited() -> bool:
    return time.time() < _limited_until


def _pace() -> None:
    """At most PER_MINUTE requests in any minute."""
    with _lock:
        now = time.time()
        while _times and now - _times[0] >= 60:
            _times.popleft()
        if len(_times) >= PER_MINUTE:
            time.sleep(60 - (now - _times[0]))
            _times.popleft()
        _times.append(time.time())


def _get(url: str, auth: str) -> dict:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json",
                                                   "Authorization": auth})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        data = response.read(MAX_JSON + 1)
    if len(data) > MAX_JSON:
        raise ValueError("response too big")
    value = json.loads(data)
    if not isinstance(value, dict):
        raise ValueError("not an object")
    return value


def _auth(user: str, password: str) -> str:
    return "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()


def _ask(account: tuple[str, str], path: str, fresh: bool = False, **params) -> dict:
    global _limited_until
    url = f"{API}{path}" + (f"?{urlencode(params)}" if params else "")
    now = time.time()
    hit = None if fresh else _cache.get(url)
    if hit and hit[0] > now:
        return hit[1]
    if limited():
        raise Limited(LIMITED)
    _pace()
    try:
        value = _get(url, _auth(*account))
    except urllib.error.HTTPError as e:
        if e.code == 429:
            try:
                wait = float(e.headers.get("Retry-After") or 60)
            except (TypeError, ValueError):
                wait = 60
            _limited_until = time.time() + max(1.0, min(wait, 86400))
            raise Limited(LIMITED) from None
        if e.code in (401, 403):
            raise KeyRefused(REFUSED) from None
        raise LookupFailed(FAILED) from None  # `from None`: never carry the request, which has the password
    except Exception:
        raise LookupFailed(FAILED) from None
    if not fresh:
        _cache[url] = (now + DAY, value)
    return value


def _str(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def _number(value) -> float | None:
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def _people(credits) -> list[str]:
    writers, artists = [], []
    for c in credits if isinstance(credits, list) else []:
        name = _str((c or {}).get("creator"))
        roles = " ".join(_str((r or {}).get("name")) for r in (c or {}).get("role") or [] if isinstance(r, dict)).casefold()
        if not name:
            continue
        if any(r in roles for r in WRITERS):
            writers.append(name)
        elif any(r in roles for r in ARTISTS):
            artists.append(name)
    return list(dict.fromkeys(writers + artists))


def _candidate(account, listed: dict) -> dict:
    detail = _ask(account, f"/issue/{listed['id']}/")
    series = detail.get("series") if isinstance(detail.get("series"), dict) else {}
    number = _str(detail.get("number"))
    names = [n for n in detail.get("name") or [] if isinstance(n, str) and n.strip()] if isinstance(detail.get("name"), list) else []
    title = _str(detail.get("title")) or (names[0].strip() if names else "") or (f"{_str(series.get('name'))} #{number}")
    m = re.match(r"(\d{4})(?:-(\d{2}))?", _str(detail.get("cover_date")))
    year, month = (int(m[1]), int(m[2]) if m[2] else None) if m else (None, None)
    image = _str(detail.get("image")) or None
    return {
        "key": "", "source": "Metron", "title": title, "authors": _people(detail.get("credits")),
        "series": _str(series.get("name")), "series_index": _number(number),
        "published": f"{year:04d}-{month:02d}" if year and month else (f"{year:04d}" if year else ""),
        "publisher": _str((detail.get("publisher") or {}).get("name")) if isinstance(detail.get("publisher"), dict) else "",
        "language": "", "isbn": "", "tags": [], "description": html_to_text(_str(detail.get("desc"))),
        "cover_url": image, "thumb_url": image, "link": _str(detail.get("resource_url")), "cover_year": year,
    }


def search(cfg: Config, *, title: str = "", hints: Hints | None = None) -> list[dict]:
    """Issues that could be this comic, best first."""
    _allowed(cfg)
    hints = hints or Hints()
    account = key(cfg)
    if not account[0]:
        raise LookupFailed("Metron needs an account in Library settings")
    series = (hints.series or title).strip()
    if not series:
        return []
    params = {"series_name": series}
    if hints.number:
        params["number"] = hints.number
    if hints.year:
        params["cover_year"] = str(hints.year)
    if hints.publisher:
        params["publisher_name"] = hints.publisher
    listed = _ask(account, "/issue/", **params).get("results")
    listed = [i for i in listed if isinstance(i, dict) and isinstance(i.get("id"), int)] if isinstance(listed, list) else []
    ours = words(title)
    listed.sort(key=lambda i: (len(ours & words(_str(i.get("issue")))),
                               bool(hints.number and _number(i.get("number")) == _number(hints.number))), reverse=True)
    return [_candidate(account, i) for i in listed[:DETAILS]]


def check_account(user: str, password: str) -> None:
    """Try an account once before it's saved. Raises ValueError, for the admin, if Metron won't take it."""
    try:
        _ask((user, password), "/publisher/", fresh=True, name="marvel")
    except KeyRefused:
        raise ValueError("Metron refused that username and password.") from None
    except Limited:
        return  # a real account, just busy
    except LookupFailed:
        raise ValueError("Loft couldn’t reach Metron to check that account; try again in a moment") from None
