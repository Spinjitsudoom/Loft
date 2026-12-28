"""What a comic file says about itself: ComicInfo.xml inside the archive, and its file name."""

import json
import zipfile

from loft import comicmeta, scanner
from loft.db import session
from loft.filemeta import read_file_meta

PINOCCHIO_NAME = "The Wonderful Adventures of Pinocchio -- Four Color, Volume 2, 1962 mar -- Dell.cbz"
FULL_INFO = """<?xml version="1.0"?>
<ComicInfo>
  <Title>The Wonderful Adventures of Pinocchio</Title><Series>Four Color</Series><Number>1203</Number>
  <Year>1962</Year><Month>3</Month><Publisher>Dell</Publisher>
  <Writer>Chase Craig</Writer><Penciller>Walt Kelly</Penciller><Inker>Walt Kelly</Inker>
  <Summary>Adapted from the film.</Summary><Genre>Disney, Fantasy</Genre><LanguageISO>en</LanguageISO>
</ComicInfo>"""


def cbz(path, info=None, info_name="ComicInfo.xml"):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("page1.png", b"not really a png")
        if info is not None:
            z.writestr(info_name, info)
    return path


def test_comicinfo_gives_series_number_date_people(tmp_path):
    meta, hints = comicmeta.read(cbz(tmp_path / "anything.cbz", FULL_INFO))
    assert meta.title == "The Wonderful Adventures of Pinocchio"
    assert (meta.series, meta.series_index) == ("Four Color", 1203.0)
    assert (meta.published, meta.publisher, meta.language) == ("1962-03", "Dell", "en")
    assert meta.authors == ["Chase Craig", "Walt Kelly"]
    assert meta.description == "Adapted from the film."
    assert (hints.number, hints.year, hints.month, hints.publisher) == ("1203", 1962, 3, "Dell")


def test_no_title_uses_series_and_number(tmp_path):
    meta, _ = comicmeta.read(cbz(tmp_path / "x.cbz", "<ComicInfo><Series>Avatar</Series><Number>4</Number></ComicInfo>"))
    assert meta.title == "Avatar #4"


def test_owner_style_name(tmp_path):
    meta, hints = comicmeta.read(cbz(tmp_path / PINOCCHIO_NAME))
    assert meta.title == "The Wonderful Adventures of Pinocchio"
    assert (meta.series, meta.publisher, meta.published, meta.series_index) == ("Four Color", "Dell", "1962-03", None)
    assert (hints.volume, hints.year, hints.month) == (2, 1962, 3)


def test_scene_style_names(tmp_path):
    meta, _ = comicmeta.read(cbz(tmp_path / "Templars 004 (2016) (digital) (Group).cbz"))
    assert (meta.title, meta.series, meta.series_index, meta.published) == ("Templars #4", "Templars", 4.0, "2016")
    meta, _ = comicmeta.read(cbz(tmp_path / "Saga #12 (2013).cbz"))
    assert (meta.series, meta.series_index) == ("Saga", 12.0)
    meta, hints = comicmeta.read(cbz(tmp_path / "X-Men v2 012 (1992).cbz"))
    assert (meta.series, meta.series_index, hints.volume) == ("X-Men", 12.0, 2)


def test_plain_name_is_just_the_title(tmp_path):
    meta, hints = comicmeta.read(cbz(tmp_path / "Junji Ito Collection.cbz"))
    assert (meta.title, meta.series) == ("Junji Ito Collection", "")
    assert hints == comicmeta.Hints()


def test_comicinfo_in_a_folder_is_read(tmp_path):
    meta, _ = comicmeta.read(cbz(tmp_path / "x.cbz", FULL_INFO, info_name="Pinocchio/comicinfo.XML"))
    assert meta.series == "Four Color"


def test_broken_comicinfo_falls_back_to_the_name(tmp_path):
    meta, _ = comicmeta.read(cbz(tmp_path / PINOCCHIO_NAME, "<ComicInfo><Series>"))
    assert (meta.series, meta.publisher) == ("Four Color", "Dell")


def test_huge_comicinfo_is_ignored(tmp_path):
    huge = "<ComicInfo><Series>Huge</Series><Summary>" + "x" * (1024 * 1024 + 10) + "</Summary></ComicInfo>"
    meta, _ = comicmeta.read(cbz(tmp_path / PINOCCHIO_NAME, huge))
    assert meta.series == "Four Color"


def test_entities_are_refused(tmp_path):
    bomb = '<!DOCTYPE x [<!ENTITY a "aaaa">]><ComicInfo><Series>&a;</Series></ComicInfo>'
    meta, _ = comicmeta.read(cbz(tmp_path / "Plain.cbz", bomb))
    assert meta.series == ""


def test_comicinfo_wins_over_the_name(tmp_path):
    meta, _ = comicmeta.read(cbz(tmp_path / PINOCCHIO_NAME, "<ComicInfo><Series>Walt Disney's Pinocchio</Series></ComicInfo>"))
    assert (meta.series, meta.publisher) == ("Walt Disney's Pinocchio", "Dell")


def test_read_file_meta_uses_comic_details(tmp_path):
    meta = read_file_meta(cbz(tmp_path / "x.cbz", FULL_INFO), "cbz")
    assert meta.title == "The Wonderful Adventures of Pinocchio" and not meta.title_from_name


def _book_with_file(cfg, path, **values):
    with session(cfg.db_path) as con:
        cols = {"title": "The Wonderful Adventures of Pinocchio", "sort_title": "wonderful adventures of pinocchio",
                "authors": '["Walt Disney"]', "added_at": 1.0, "updated_at": 1.0, **values}
        bid = con.execute(f"INSERT INTO books({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                          tuple(cols.values())).lastrowid
        con.execute("INSERT INTO book_files(book_id, path, format, size, mtime, root) VALUES (?, ?, 'cbz', 1, 1, ?)",
                    (bid, str(path), str(path.parent)))
    return bid


def test_read_comics_once_fills_only_empty_unlocked_fields(cfg):
    path = cbz(cfg.books_dirs[0] / PINOCCHIO_NAME)
    bid = _book_with_file(cfg, path, published="1939", locked=json.dumps(["publisher"]))
    assert scanner.read_comics_once(cfg) == 1
    with session(cfg.db_path) as con:
        row = con.execute("SELECT published, publisher, series FROM books WHERE id = ?", (bid,)).fetchone()
    assert (row["published"], row["publisher"], row["series"]) == ("1939", "", "Four Color")
    assert scanner.read_comics_once(cfg) == 0


def test_book_hints_prefer_the_file(cfg):
    bid = _book_with_file(cfg, cbz(cfg.books_dirs[0] / PINOCCHIO_NAME), published="1939")
    hints = comicmeta.book_hints(cfg, bid)
    assert (hints.year, hints.publisher, hints.series) == (1962, "Dell", "Four Color")


# ---------- loose names, and names from inside the archive (the inbox) ----------

import pytest  # noqa: E402

from loft.comicmeta import Hints, inner_name, name_sure, parse_name  # noqa: E402

LOOSE = [
    ("Valor 003 (EC - Aug 1955) (no ibc) (Ontology)", Hints("Valor", "3", 1955, 8, "EC")),
    ("Secret Wars 01 of 09 (2015)", Hints("Secret Wars", "1", 2015)),
    ("Infinity Gauntlet 1 of 6 (1991)", Hints("Infinity Gauntlet", "1", 1991)),
    ("Infinity Gauntlet 001 (of 006) (1991)", Hints("Infinity Gauntlet", "1", 1991)),
    ("Valiant 053 [1963-10-05] [TUBCBG]", Hints("Valiant", "53", 1963, 10)),
    ("Uncanny X-Men 142 (2)", Hints("Uncanny X-Men", "142")),
    ("World of Warcraft #08", Hints("World of Warcraft", "8")),
    ("Extracurricular Activities 001 (2011) (Digital) (Shadowcat-Empire)", Hints("Extracurricular Activities", "1", 2011)),
    ("Approved for Adoption Vol. 02", Hints("Approved for Adoption", "", None, None, "", 2)),
    ("Little Lulu 025 Jul 1950", Hints("Little Lulu", "25", 1950, 7)),
    ("X-Men v2 012 (1992)", Hints("X-Men", "12", 1992, None, "", 2)),
    ("The Valiant Era Companion (1994-03) (digital) (d'argh-Empire)", Hints("The Valiant Era Companion", "", 1994, 3)),
    ("Valiant Annual 1972", Hints("Valiant Annual", "", 1972)),
    ("Vagabond v11 c100 - The Real Thing", Hints("Vagabond", "100", None, None, "", 11)),
    ("uwasa_no_midori-kun_v03_ch15_[SW_SL]", Hints("uwasa no midori-kun", "15", None, None, "", 3)),
    ("U.S.Avengers 002 David Nakayama Variant", Hints("U.S.Avengers", "2")),
    ("Valiant 0296 [1968-06-01]", Hints("Valiant", "296", 1968, 6)),
    ("Valor-03", Hints("Valor", "3")),
    ("Spider-Man 12", Hints("Spider-Man", "12")),
]


@pytest.mark.parametrize("name, hints", LOOSE)
def test_loose_names(name, hints):
    meta, found = parse_name(name)
    assert found == hints
    assert meta.series == hints.series
    assert meta.title == (f"{hints.series} #{hints.number}" if hints.number else hints.series)


@pytest.mark.parametrize("name", ["0001", "001", "9232114fcf5d3f3465bc97ca214596f0", "", "  (2011) "])
def test_no_name_in_these(name):
    assert parse_name(name) is None


def test_inner_names(tmp_path):
    def cbz(name, members):
        p = tmp_path / name
        with zipfile.ZipFile(p, "w") as z:
            for m in members:
                z.writestr(m, b"x")
        return p
    assert inner_name(cbz("a.cbz", ["Valor 003 (EC - Aug 1955)/01.jpg", "Valor 003 (EC - Aug 1955)/02.jpg"])) \
        == "Valor 003 (EC - Aug 1955)"
    assert inner_name(cbz("b.cbz", ["Valiant 053 [1963-10-05] - 01.jpg", "Valiant 053 [1963-10-05] - 02.jpg",
                                    "Valiant 053 [1963-10-05] - 03.jpg"])) == "Valiant 053 [1963-10-05]"
    assert inner_name(cbz("c.cbz", ["001.jpg", "002.jpg"])) == ""
    assert inner_name(cbz("d.cbz", ["0001/001.jpg", "0001/002.jpg"])) == ""
    broken = tmp_path / "e.cbz"
    broken.write_bytes(b"PK\x03\x04 not really")
    assert inner_name(broken) == ""


def test_name_sure():
    assert name_sure(Hints("Valor", "3", 1955))
    assert not name_sure(Hints("UXM", "250"))
    assert not name_sure(Hints("Valiant Annual", "", 1972))
    assert not name_sure(Hints("Spider-Man", "2099", 1992))   # "Spider-Man 2099" is a series, not issue 2099


def test_comics_without_a_cover_get_one_from_their_file_once_per_rar_tool(cfg, make_cbz):
    bid = _book_with_file(cfg, make_cbz(cfg.books_dirs[0] / "Uncanny X-Men 267.cbz"), has_cover=0)
    kept = _book_with_file(cfg, make_cbz(cfg.books_dirs[0] / "Other.cbz"), has_cover=0, locked=json.dumps(["cover"]))
    assert scanner.comic_covers_once(cfg, tool="tar.exe") == 1
    with session(cfg.db_path) as con:
        covers = dict(con.execute("SELECT id, has_cover FROM books").fetchall())
    assert covers[bid] == 1 and covers[kept] == 0        # a cover the admin removed stays removed
    assert scanner.comic_covers_once(cfg, tool="tar.exe") == 0
    with session(cfg.db_path) as con:
        con.execute("UPDATE books SET has_cover = 0 WHERE id = ?", (bid,))
    assert scanner.comic_covers_once(cfg, tool="7z.exe") == 1   # a new RAR tool tries again
