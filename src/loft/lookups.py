"""Looking a book up online, in every source that might know it, at once.

- Hardcover, when the admin has saved a token: the series a book is in and its number, and
  descriptions for most modern books.
- Google Books, when the admin has saved a key: the editions themselves (English manga volumes too).
- ISBNdb, when the admin has saved a key: editions by ISBN, with publisher, date and synopsis.
- Open Library, always.
- Comic Vine and Metron, for comics, when the admin has saved a key or an account: issue by issue,
  steered by what the comic's file says (series, number, year, publisher). Listed first for comics.
- AniList, for comics (books shown page by page). Any other book asks it only when nothing else
  found anything, so ordinary novels don't send their titles to a manga site.

Matches are listed in that order. A source that can't be asked is passed over while others found
something; when nothing was found, the message says which didn't answer.
"""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from functools import partial

from . import anilist, comicvine, googlebooks, hardcover, isbndb, metron, openlibrary
from .comicmeta import Hints
from .config import Config
from .openlibrary import LookupFailed, LookupsOff, normal_isbn


# Language codes as Open Library gives them (ISO 639-2) said the way the others say them.
LANGUAGES = {"eng": "en", "fre": "fr", "fra": "fr", "ger": "de", "deu": "de", "spa": "es", "ita": "it",
             "por": "pt", "jpn": "ja", "rus": "ru", "dut": "nl", "nld": "nl", "chi": "zh", "zho": "zh",
             "kor": "ko", "pol": "pl", "swe": "sv", "dan": "da", "nor": "no", "fin": "fi", "tur": "tr",
             "ara": "ar", "heb": "he", "gre": "el", "ell": "el", "cze": "cs", "ces": "cs", "hun": "hu"}


def _language(code: str) -> str:
    code = (code or "").strip().lower()
    return LANGUAGES.get(code, code)


def _ranked(found: list[dict], lang: str) -> list[dict]:
    """Within a source: editions in the reader's language first, then those with a description
    (Open Library's come separately, so they count as having one)."""
    want = _language(lang.split("-")[0]) if lang else ""
    for c in found:
        c["language"] = _language(c.get("language", ""))
    return sorted(found, key=lambda c: (bool(want) and c["language"] not in ("", want),
                                        c["source"] != "Open Library" and not c.get("description")))


def _open_library(cfg: Config, **query) -> list[dict]:
    return [{**c, "source": "Open Library"} for c in openlibrary.search(cfg, **query)]


def _attempt(call):
    """(matches, None), or ([], the failure) when the source couldn't be asked."""
    try:
        return call(), None
    except LookupsOff:
        raise
    except LookupFailed as e:
        return [], e


def _ask(sources: list[tuple[str, object]]) -> list[tuple[str, list[dict], LookupFailed | None]]:
    if len(sources) == 1:
        name, call = sources[0]
        return [(name, *_attempt(call))]
    with ThreadPoolExecutor(len(sources)) as pool:
        futures = [(name, pool.submit(_attempt, call)) for name, call in sources]
        return [(name, *f.result()) for name, f in futures]


def _names(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


STOPWORDS = {"a", "an", "the", "and", "of", "in", "on", "to", "for", "de", "la", "le", "el", "der", "die", "das"}


def _words(title: str) -> set[str]:
    return {w for w in re.findall(r"[^\W_]+", (title or "").casefold()) if w not in STOPWORDS and len(w) > 1}


def resembles(title: str, other: str) -> bool:
    """Whether two titles could be the same book: a word in common, or nothing to compare with."""
    a, b = _words(title), _words(other)
    return not a or not b or bool(a & b)


COMIC_SOURCES = ("Comic Vine", "Metron")


def merge_issues(found: list[dict]) -> list[dict]:
    """The same issue from Comic Vine and Metron is one match: Comic Vine's details, Metron's where
    Comic Vine has none, and Comic Vine's credit."""
    out: list[dict] = []
    by_issue: dict[tuple, dict] = {}
    for c in found:
        if c.get("source") not in COMIC_SOURCES or not c.get("series") or c.get("series_index") is None:
            out.append(c)
            continue
        same = (c["series"].casefold(), c["series_index"], c.get("cover_year"))
        first = by_issue.get(same)
        if first is None:
            by_issue[same] = c
            out.append(c)
            continue
        for k, v in c.items():
            if k not in ("source", "link") and v not in (None, "", []) and first.get(k) in (None, "", []):
                first[k] = v
    return out


def _comic_sources(cfg: Config, title: str, hints: Hints, asked: list | None = None) -> list[tuple[str, object]]:
    sources = []
    if comicvine.key(cfg):
        sources.append(("Comic Vine", partial(comicvine.search, cfg, title=title, hints=hints,
                                              asked=[] if asked is None else asked)))
    if metron.key(cfg)[0]:
        sources.append(("Metron", partial(metron.search, cfg, title=title, hints=hints)))
    return sources


def _sources(cfg: Config, query: dict, *, comic: bool, has_title: bool) -> list[tuple[str, object]]:
    sources = []
    if hardcover.key(cfg):
        sources.append(("Hardcover", partial(hardcover.search, cfg, **query)))
    if googlebooks.key(cfg):
        sources.append(("Google Books", partial(googlebooks.search, cfg, **query)))
    if isbndb.key(cfg)[0]:
        sources.append(("ISBNdb", partial(isbndb.search, cfg, **query)))
    sources.append(("Open Library", partial(_open_library, cfg, **query)))
    if comic and has_title:
        sources.append(("AniList", partial(anilist.search, cfg, title=query["title"], author=query["author"])))
    return sources


def _same(c: dict) -> tuple:
    return (c.get("isbn") or "",) if c.get("isbn") else (c.get("title", "").casefold(), c.get("published", ""))


def _together(by_isbn, by_title, title: str):
    """A source's matches by ISBN (those whose title could be this book's), then by title, each once.
    A file's ISBN is sometimes another book's: by ISBN alone that finds the other book."""
    titled = {name: (matches, error) for name, matches, error in by_title}
    joined = []
    for name, matches, error in by_isbn:
        extra, extra_error = titled.pop(name, ([], None))
        seen, both = set(), []
        for c in [c for c in matches if resembles(title, c.get("title", ""))] + extra:
            if _same(c) not in seen:
                seen.add(_same(c))
                both.append(c)
        joined.append((name, both, None if both else error or extra_error))
    return joined + [(name, matches, error) for name, (matches, error) in titled.items()]


def search(cfg: Config, *, title: str = "", author: str = "", isbn: str = "", comic: bool = False,
           lang: str = "", hints: Hints | None = None, failed: list | None = None,
           errors: list | None = None, asked: list | None = None) -> list[dict]:
    """Matches from every source. `failed`, when given, gets the names of the sources that didn't answer
    (autofill must know when a comic database failed, even though another source answered); `asked`
    gets where Comic Vine looked."""
    has_title = bool((title or "").strip())
    by_isbn = len(normal_isbn(isbn)) in (10, 13)
    if not has_title and not by_isbn and not (comic and hints and hints.series):
        raise ValueError("Give a title or an ISBN to look for")
    openlibrary._allowed(cfg)
    query = {"title": title, "author": author, "isbn": isbn}
    ask_anilist = ("AniList", partial(anilist.search, cfg, title=title, author=author))
    comics = _comic_sources(cfg, title, hints or Hints(), asked) if comic and (has_title or (hints and hints.series)) else []
    first = _sources(cfg, query, comic=comic, has_title=has_title)
    # With an ISBN and a title, both are looked for: the title too, in case the ISBN is another book's.
    second = _sources(cfg, {**query, "isbn": ""}, comic=False, has_title=False) if by_isbn and has_title else []
    results = _ask(comics + first + second)
    comic_results, results = results[:len(comics)], results[len(comics):]
    if second:
        results = _together(results[:len(first)], results[len(first):], title)
    results = comic_results + results
    if has_title and not comic and not any(found for _, found, _ in results):
        results += _ask([ask_anilist])

    found = merge_issues([c for _, matches, _ in results for c in _ranked(matches, lang)])
    if failed is not None:
        failed.extend(name for name, _, e in results if e)
    if errors is not None:
        errors.extend((name, e) for name, _, e in results if e)
    if found:
        return found
    failed = [(name, e) for name, _, e in results if e]
    if len(failed) == 1:
        raise failed[0][1]
    if failed:
        raise LookupFailed(f"{_names([n for n, _ in failed])} didn’t answer; "
                           "try again in a moment, or fill the details in by hand")
    return []
