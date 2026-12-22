"""LibriVox recordings: searched and fetched from archive.org, kept as audiobooks (librivox.py)."""

import io
import json
from urllib.parse import parse_qs, unquote, urlparse

import pytest
from PIL import Image

from loft import librivox
from loft.db import session
from loft.openlibrary import LookupFailed, LookupsOff

SEARCH = {"response": {"numFound": 21, "docs": [
    {"identifier": "secret_garden_librivox", "title": "The Secret Garden", "creator": "Frances Hodgson Burnett",
     "runtime": "9:08:12", "language": "eng"},
    {"identifier": "garden_party_librivox", "title": "The Garden Party", "creator": ["Katherine Mansfield"],
     "runtime": "52:00", "language": ["eng"]},
]}}


def jpeg(size):
    out = io.BytesIO()
    Image.new("RGB", size, (40, 90, 60)).save(out, "JPEG")
    return out.getvalue()


def item(files=None, **meta):
    return {"metadata": {"identifier": "secret_garden_librivox", "title": "The Secret Garden",
                         "creator": "Frances Hodgson Burnett", "language": "eng",
                         "collection": ["librivoxaudio", "audio_bookspoetry"],
                         "description": "<p>A Librivox recording.</p>", **meta},
            "files": files if files is not None else [
                {"name": "garden_02_64kb.mp3", "format": "64Kbps MP3", "title": "02 - \\'The Cry\\'", "length": "61.5"},
                {"name": "garden_01_64kb.mp3", "format": "64Kbps MP3", "title": "01 - No One Left", "length": "13:28"},
                {"name": "garden_03 x_64kb.mp3", "format": "64Kbps MP3", "length": "1:02:03"},
                {"name": "garden_01_128kb.mp3", "format": "128Kbps MP3", "title": "01", "length": "13:28"},
                {"name": "small.jpg", "format": "JPEG", "size": "100"},
                {"name": "big.jpg", "format": "JPEG", "size": "900"},
            ]}


LIBRIVOX = {"books": [
    {"title": "Secret Garden", "url_iarchive": "http://www.archive.org/details/other_garden_librivox",
     "description": "Wrong one", "sections": []},
    {"title": "Secret Garden", "url_iarchive": "https://archive.org/details/secret_garden_librivox",
     "description": "<p>Mary Lennox, a <b>spoiled</b> orphan.</p>",
     "sections": [{"section_number": "1", "readers": [{"display_name": "Karen Savage"}]},
                  {"section_number": "2", "readers": [{"display_name": "Karen Savage"}, {"display_name": "Kara"}]}]},
]}


@pytest.fixture
def net(monkeypatch):
    """A fake archive.org and LibriVox: answers by URL, and remembers what was asked."""
    answers = {}
    asked = []

    def get(url, limit):
        asked.append(url)
        for start, answer in answers.items():
            if url.startswith(start):
                if isinstance(answer, Exception):
                    raise answer
                return answer if isinstance(answer, bytes) else json.dumps(answer).encode()
        raise OSError(f"not faked: {url}")

    monkeypatch.setattr(librivox, "_get", get)
    librivox._cache.clear()
    answers["https://archive.org/advancedsearch.php"] = SEARCH
    answers["https://archive.org/metadata/secret_garden_librivox"] = item()
    answers["https://archive.org/download/secret_garden_librivox/big.jpg"] = jpeg((300, 300))
    answers["https://librivox.org/api/feed/audiobooks/"] = LIBRIVOX
    return answers, asked


def test_search_asks_archive_for_words_in_title_or_author(cfg, net):
    _, asked = net
    found = librivox.search(cfg, "Secret garden!")
    query = parse_qs(urlparse(asked[0]).query)
    assert "collection:librivoxaudio" in query["q"][0]
    assert "secret" in query["q"][0].casefold() and "garden" in query["q"][0].casefold()
    assert "title:" in query["q"][0] and "creator:" in query["q"][0]
    assert query["sort[]"] == ["downloads desc"]
    first, second = found["results"]
    assert first == {"item": "secret_garden_librivox", "title": "The Secret Garden",
                     "authors": ["Frances Hodgson Burnett"], "seconds": 32892.0, "language": "English",
                     "book_id": None}
    assert second["seconds"] == 3120.0 and second["authors"] == ["Katherine Mansfield"]
    assert found["page"] == 1 and found["more"] is True   # 21 found, 20 a page


def test_search_marks_kept_books(cfg, net):
    bid = librivox.keep(cfg, "secret_garden_librivox")
    librivox._cache.clear()
    assert librivox.search(cfg, "garden")["results"][0]["book_id"] == bid


def test_search_is_cached(cfg, net):
    _, asked = net
    librivox.search(cfg, "garden")
    librivox.search(cfg, " Garden ")
    assert len(asked) == 1


def test_search_without_words_lists_the_most_listened(cfg, net):
    _, asked = net
    librivox.search(cfg, "  ")
    query = parse_qs(urlparse(asked[0]).query)
    assert query["q"] == ["collection:librivoxaudio"] and query["sort[]"] == ["downloads desc"]


def test_item_tracks_in_order_with_lengths(cfg, net):
    bid = librivox.keep(cfg, "secret_garden_librivox")
    with session(cfg.db_path) as con:
        tracks = con.execute("SELECT * FROM audio_tracks WHERE book_id = ? ORDER BY number", (bid,)).fetchall()
    assert [t["title"] for t in tracks] == ["No One Left", "'The Cry'", "garden_03 x_64kb"]
    assert [t["seconds"] for t in tracks] == [808.0, 61.5, 3723.0]
    assert unquote(tracks[2]["url"]) == "https://archive.org/download/secret_garden_librivox/garden_03 x_64kb.mp3"
    assert " " not in tracks[2]["url"]


def test_item_without_mp3s_is_refused(cfg, net):
    answers, _ = net
    answers["https://archive.org/metadata/secret_garden_librivox"] = item(files=[{"name": "a.jpg", "format": "JPEG"}])
    with pytest.raises(LookupFailed, match="no chapters"):
        librivox.keep(cfg, "secret_garden_librivox")


def test_item_outside_librivox_is_refused(cfg, net):
    answers, _ = net
    answers["https://archive.org/metadata/secret_garden_librivox"] = item(collection="opensource_audio")
    with pytest.raises(ValueError):
        librivox.keep(cfg, "secret_garden_librivox")
    with pytest.raises(ValueError):
        librivox.keep(cfg, "../etc/passwd")


def test_item_odd_metadata(cfg, net):
    answers, _ = net
    answers["https://archive.org/metadata/secret_garden_librivox"] = item(
        creator=["Frances Hodgson Burnett", "Someone Else"], description=["<p>One</p>", "<p>Two</p>"],
        title=["The Secret Garden"])
    answers["https://librivox.org/api/feed/audiobooks/"] = OSError("down")
    bid = librivox.keep(cfg, "secret_garden_librivox")
    with session(cfg.db_path) as con:
        row = con.execute("SELECT * FROM books WHERE id = ?", (bid,)).fetchone()
    assert row["title"] == "The Secret Garden"
    assert json.loads(row["authors"]) == ["Frances Hodgson Burnett", "Someone Else"]
    assert "One" in row["description"] and "<p>" not in row["description"]


def test_keep_stores_book_tracks_cover_readers(cfg, net):
    bid = librivox.keep(cfg, "secret_garden_librivox")
    with session(cfg.db_path) as con:
        row = con.execute("SELECT * FROM books WHERE id = ?", (bid,)).fetchone()
        readers = [json.loads(r[0]) for r in con.execute(
            "SELECT readers FROM audio_tracks WHERE book_id = ? ORDER BY number", (bid,))]
    assert (row["source"], row["source_id"]) == ("librivox", "secret_garden_librivox")
    assert row["title_from_name"] == 0 and row["language"] == "English"
    assert row["description"] == "Mary Lennox, a spoiled orphan."
    assert row["has_cover"] == 1 and row["spine_colors"]
    assert (cfg.cover_dir / f"{bid}-240.jpg").exists()
    assert readers == [["Karen Savage"], ["Karen Savage", "Kara"], []]


def test_keep_without_librivox_api(cfg, net):
    answers, _ = net
    answers["https://librivox.org/api/feed/audiobooks/"] = TimeoutError()
    answers["https://archive.org/download/secret_garden_librivox/big.jpg"] = OSError("no cover")
    bid = librivox.keep(cfg, "secret_garden_librivox")
    with session(cfg.db_path) as con:
        row = con.execute("SELECT * FROM books WHERE id = ?", (bid,)).fetchone()
    assert row["description"] == "A Librivox recording." and row["has_cover"] == 0


def test_keep_twice_gives_one_book(cfg, net):
    _, asked = net
    first = librivox.keep(cfg, "secret_garden_librivox")
    count = len(asked)
    assert librivox.keep(cfg, "secret_garden_librivox") == first
    assert len(asked) == count   # the kept one, without asking again
    with session(cfg.db_path) as con:
        assert con.execute("SELECT COUNT(*) FROM books WHERE source = 'librivox'").fetchone()[0] == 1


def test_keep_race_gives_one_book(cfg, net, monkeypatch):
    """Someone else kept it while this one was fetching: theirs is used."""
    real = librivox._fetch_item

    def slow(cfg_, item_):
        found = real(cfg_, item_)
        monkeypatch.setattr(librivox, "_fetch_item", real)
        other = librivox.keep(cfg_, item_)
        found["_other"] = other
        return found

    monkeypatch.setattr(librivox, "_fetch_item", slow)
    bid = librivox.keep(cfg, "secret_garden_librivox")
    with session(cfg.db_path) as con:
        assert con.execute("SELECT COUNT(*) FROM books WHERE source = 'librivox'").fetchone()[0] == 1
        assert con.execute("SELECT id FROM books WHERE source = 'librivox'").fetchone()[0] == bid


def test_lookups_off_refuses(cfg, net):
    from loft.libsettings import update_library
    update_library(cfg, {"online_lookups": False})
    with pytest.raises(LookupsOff):
        librivox.search(cfg, "garden")
    with pytest.raises(LookupsOff):
        librivox.keep(cfg, "secret_garden_librivox")


def test_slow_archive_gives_a_message(cfg, net):
    answers, _ = net
    answers["https://archive.org/advancedsearch.php"] = TimeoutError()
    with pytest.raises(LookupFailed, match="LibriVox"):
        librivox.search(cfg, "garden")
    answers["https://archive.org/metadata/secret_garden_librivox"] = b"not json"
    with pytest.raises(LookupFailed):
        librivox.keep(cfg, "secret_garden_librivox")


def test_search_by_language_and_total(cfg, net):
    _, asked = net
    found = librivox.search(cfg, "garden", lang="German")
    assert "language:(ger OR deu OR German)" in parse_qs(urlparse(asked[0]).query)["q"][0]
    assert found["total"] == 21
    with pytest.raises(ValueError):
        librivox.search(cfg, "garden", lang="Klingon")


def test_search_mixes_title_and_author_words(cfg, net):
    """'dickens christmas': one word from the author, one from the title."""
    _, asked = net
    librivox.search(cfg, "Dickens christmas")
    q = parse_qs(urlparse(asked[0]).query)["q"][0]
    assert "(title:dickens OR creator:dickens) AND (title:christmas OR creator:christmas)" in q


def test_search_words_are_never_query_operators(cfg, net):
    """'War AND Peace' searched as words; archive.org refuses a query with a stray AND, OR or NOT."""
    _, asked = net
    librivox.search(cfg, "War AND Peace or NOT")
    q = parse_qs(urlparse(asked[0]).query)["q"][0]
    words = q.split("collection:librivoxaudio AND ", 1)[1]
    assert "(title:and OR creator:and)" in words and "(title:not OR creator:not)" in words
    assert " NOT " not in words and "(AND" not in words and ":AND" not in words
