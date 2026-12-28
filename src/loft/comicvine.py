"""Comic details from Comic Vine (comicvine.gamespot.com), issue by issue: series, number, date,
writers and artists, description and cover.

It needs the admin's own API key (free with a Comic Vine account, for non-commercial use), saved in
Library settings; without one it isn't asked. Comic Vine supports 200 requests per resource an
hour and blocks clients that ask too fast, so Loft asks at most once a second, remembers answers
for a day (series runs for a week), and only fetches the full details of the best few issues. Its
terms ask for a link back wherever its details are shown: every match carries the issue's page.
"""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlencode

from . import libsettings
from .calibre import html_to_text
from .comicmeta import Hints, words
from .config import Config
from .openlibrary import MAX_JSON, TIMEOUT, USER_AGENT, LookupFailed, _allowed

API = "https://comicvine.gamespot.com/api"
GAP = 1.0           # seconds between requests
DAY = 86400
WEEK = 7 * DAY
DETAILS = 5         # issues whose full details are fetched
RESULTS = 10
PER_HOUR = 190      # requests to each kind of resource in an hour; Comic Vine allows 200
LIMIT_FOR = 3600    # seconds to leave Comic Vine alone after it says the key is limited
ISSUE_LIST = "id,name,issue_number,cover_date,volume,image,site_detail_url"
ISSUE_DETAIL = ISSUE_LIST + ",description,deck,person_credits"
VOLUME = "id,name,start_year,publisher,count_of_issues"
WRITERS = ("writer", "script", "plotter", "story")
ARTISTS = ("penciler", "penciller", "artist", "pencils")
FAILED = "Comic Vine didn’t answer; try again in a moment, or fill the details in by hand"
REFUSED = "Comic Vine refused the key saved in Library settings; check it there"
LIMITED = "Comic Vine’s limit for this key is used up for now; try again in an hour"


class KeyRefused(LookupFailed):
    pass


class Limited(LookupFailed):
    pass


_lock = threading.Lock()
_last = 0.0
_limited_until = 0.0
_cache: dict[tuple, tuple[float, dict]] = {}
_used: dict[str, list[float]] = {}  # when each kind of resource ("issue", "search"…) was asked, this hour


def key(cfg: Config) -> str:
    return libsettings.comicvine_key(cfg)


def limited() -> bool:
    return time.time() < _limited_until


def _get(url: str) -> dict:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        data = response.read(MAX_JSON + 1)
    if len(data) > MAX_JSON:
        raise ValueError("response too big")
    value = json.loads(data)
    if not isinstance(value, dict):
        raise ValueError("not an object")
    return value


def _ask(api_key: str, path: str, fresh: bool = False, **params) -> dict:
    """One answer from Comic Vine: from the cache, else asked (at most one request each GAP).
    `fresh` neither reads nor keeps a cached answer (checking a new key must really ask)."""
    global _last, _limited_until
    cache_key = (path, tuple(sorted(params.items())))  # never the key itself
    now = time.time()
    hit = None if fresh else _cache.get(cache_key)
    if hit and hit[0] > now:
        return hit[1]
    if limited():
        raise Limited(LIMITED)
    url = f"{API}{path}?{urlencode({'api_key': api_key, 'format': 'json', **params})}"
    with _lock:
        wait = _last + GAP - time.time()
        if wait > 0:
            time.sleep(wait)
        _last = time.time()
        kind = path.strip("/").split("/")[0].split("-")[0]
        used = [t for t in _used.get(kind, []) if t > _last - 3600]
        if len(used) >= PER_HOUR:
            _used[kind] = used
            _limited_until = used[0] + 3600  # rest until the oldest of this hour's requests is an hour old
            raise Limited(LIMITED)
        _used[kind] = used + [_last]
        try:
            value = _get(url)
        except urllib.error.HTTPError as e:
            if e.code in (420, 429):
                _limited_until = time.time() + LIMIT_FOR
                raise Limited(LIMITED) from None
            if e.code in (401, 403):
                raise KeyRefused(REFUSED) from None
            raise LookupFailed(FAILED) from None  # `from None`: the error would carry the URL, and the key in it
        except Exception:
            raise LookupFailed(FAILED) from None
    status = value.get("status_code")
    if status == 100:
        raise KeyRefused(REFUSED)
    if status == 107:
        _limited_until = time.time() + LIMIT_FOR
        raise Limited(LIMITED)
    if status != 1:
        raise LookupFailed(FAILED)
    if not fresh:
        _cache[cache_key] = (now + (WEEK if path.startswith("/volume") else DAY), value)
    return value


def _results(value: dict) -> list[dict]:
    r = value.get("results")
    if isinstance(r, dict):
        return [r]
    return [x for x in r if isinstance(x, dict)] if isinstance(r, list) else []


def _str(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def _year_month(date: str) -> tuple[int | None, int | None]:
    m = re.match(r"(\d{4})(?:-(\d{2}))?", date or "")
    return (int(m[1]), int(m[2]) if m[2] else None) if m else (None, None)


def _volume(api_key: str, issue: dict) -> dict:
    vid = (issue.get("volume") or {}).get("id")
    if not isinstance(vid, int):
        return {}
    found = _results(_ask(api_key, f"/volume/4050-{vid}/", field_list=VOLUME))
    return found[0] if found else {}


def _people(credits) -> list[str]:
    writers, artists = [], []
    for c in credits if isinstance(credits, list) else []:
        name, roles = _str((c or {}).get("name")), _str((c or {}).get("role")).casefold()
        if not name:
            continue
        if any(r in roles for r in WRITERS):
            writers.append(name)
        elif any(r in roles for r in ARTISTS):
            artists.append(name)
    return list(dict.fromkeys(writers + artists))


def _number(value) -> float | None:
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def _score(issue: dict, title: str, hints: Hints) -> tuple:
    """Higher is better: title words found, then year, month, publisher and number agreeing."""
    volume = _str((issue.get("volume") or {}).get("name"))
    name = _str(issue.get("name"))
    ours = words(title)
    theirs = words(name) | words(volume)
    found = len(ours & theirs) / len(ours) if ours else 0
    year, month = _year_month(_str(issue.get("cover_date")))
    return (round(found, 2),
            bool(hints.year and year and abs(hints.year - year) <= 1),
            bool(hints.month and month == hints.month and hints.year == year),
            bool(hints.series and words(hints.series) <= words(volume)),
            bool(hints.number and _number(issue.get("issue_number")) == _number(hints.number)))


def _candidate(api_key: str, issue: dict) -> dict:
    detail = (_results(_ask(api_key, f"/issue/4000-{issue['id']}/", field_list=ISSUE_DETAIL)) or [issue])[0]
    volume = _volume(api_key, issue)
    year, month = _year_month(_str(detail.get("cover_date")))
    series = _str((detail.get("volume") or {}).get("name")) or _str(volume.get("name"))
    number = _str(detail.get("issue_number"))
    image = detail.get("image") if isinstance(detail.get("image"), dict) else {}
    cover = _str(image.get("original_url")) or None
    description = html_to_text(_str(detail.get("description"))) or _str(detail.get("deck"))
    return {
        "key": "", "source": "Comic Vine",
        "title": _str(detail.get("name")) or (f"{series} #{number}" if number else series),
        "authors": _people(detail.get("person_credits")),
        "series": series, "series_index": _number(number),
        "published": f"{year:04d}-{month:02d}" if year and month else (f"{year:04d}" if year else ""),
        "publisher": _str((volume.get("publisher") or {}).get("name")),
        "language": "", "isbn": "", "tags": [], "description": description,
        "cover_url": cover, "thumb_url": _str(image.get("medium_url")) or cover,
        "link": _str(detail.get("site_detail_url")), "cover_year": year,
    }


def _volume_order(v: dict, hints: Hints) -> tuple:
    """Runs most likely to hold this issue first: ones long enough to reach its number, then the exact
    name, then ones started by its year, then the newest. Without a year, "Uncanny X-Men 254" is the
    1963 run, not the three newest that stop near #20."""
    number, count = _number(hints.number), _number(v.get("count_of_issues"))
    return (bool(number and count and number > count and number >= 1),
            words(_str(v.get("name"))) != words(hints.series or ""),
            not (hints.year and (_number(v.get("start_year")) or 9999) <= hints.year),
            -(_number(v.get("start_year")) or 0))


def _run_name(v: dict) -> str:
    """"Uncanny X-Men Annual (2006, 1 issue)", for saying where Loft looked."""
    count = _number(v.get("count_of_issues"))
    said = [s for s in (_str(v.get("start_year")),
                        f"{count:g} issue{'' if count == 1 else 's'}" if count is not None else "") if s]
    return f"{_str(v.get('name'))} ({', '.join(said)})" if said else _str(v.get("name"))


def search(cfg: Config, *, title: str = "", hints: Hints | None = None, asked: list | None = None) -> list[dict]:
    """Issues that could be this comic, best first. `asked`, when given, gets where Comic Vine looked:
    the runs it asked for the issue, and any search by words."""
    asked = [] if asked is None else asked
    _allowed(cfg)
    hints = hints or Hints()
    api_key = key(cfg)
    if not api_key:
        raise LookupFailed("Comic Vine needs a key in Library settings")
    found: list[dict] = []
    if hints.series and hints.number:
        name = hints.series.replace(",", " ")
        volumes = _results(_ask(api_key, "/volumes/", filter=f"name:{name}", field_list=VOLUME, limit=RESULTS))
        volumes.sort(key=lambda v: _volume_order(v, hints))
        if volumes and not _volume_order(volumes[0], hints)[0]:
            volumes = [v for v in volumes if not _volume_order(v, hints)[0]]   # skip runs too short to reach it
        if not volumes:
            asked.append(f"no run named “{hints.series}”")
        for v in volumes[:3]:
            if isinstance(v.get("id"), int):
                asked.append(_run_name(v))
                found += _results(_ask(api_key, "/issues/", filter=f"volume:{v['id']},issue_number:{hints.number}",
                                       field_list=ISSUE_LIST, limit=RESULTS))
    if not found and (title or hints.series).strip():
        asked.append(f"a search for “{(title or hints.series).strip()}”")
        found = _results(_ask(api_key, "/search/", query=(title or hints.series).strip(), resources="issue",
                              field_list=ISSUE_LIST, limit=RESULTS))
    found = [i for i in found if isinstance(i.get("id"), int)]
    found.sort(key=lambda i: _score(i, title or hints.series, hints), reverse=True)
    return [_candidate(api_key, i) for i in found[:DETAILS]]


def check_key(value: str) -> None:
    """Try a key once before it's saved. Raises ValueError, for the admin, if Comic Vine won't take it."""
    try:
        _ask(value, "/search/", fresh=True, query="batman", resources="volume", field_list="id", limit=1)
    except KeyRefused:
        raise ValueError("Comic Vine refused that key. Check it was copied whole.") from None
    except Limited:
        return  # a real key, just busy
    except LookupFailed:
        raise ValueError("Loft couldn’t reach Comic Vine to check that key; try again in a moment") from None
