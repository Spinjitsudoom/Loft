"""A file's real kind, from its first bytes (the inbox's files are often named by a hash)."""
import zipfile

from conftest import png
from loft.sniff import is_hash, sniff


def test_content_wins_over_the_extension(tmp_path, make_cbz, make_pdf):
    cbz = make_cbz(tmp_path / "x.cbr")
    assert sniff(cbz) == ("cbz", "book")
    pdf = make_pdf(tmp_path / "made.pdf")
    bare = tmp_path / "abc"
    bare.write_bytes(pdf.read_bytes())
    assert sniff(bare) == ("pdf", "book")


def test_epub_is_told_from_a_comic_zip(tmp_path, make_epub):
    epub = make_epub(tmp_path / "book.zip", title="T", author="A")
    assert sniff(epub) == ("epub", "book")
    comic = tmp_path / "pages.zip"
    with zipfile.ZipFile(comic, "w") as z:
        for i in range(3):
            z.writestr(f"{i:03}.png", png((i, 0, 0)))
    assert sniff(comic) == ("cbz", "book")
    books = tmp_path / "books.zip"
    with zipfile.ZipFile(books, "w") as z:
        z.writestr("a.epub", b"x")
        z.writestr("b.epub", b"y")
    assert sniff(books) == (None, "notbook")


def test_kindle_and_fb2(tmp_path):
    kindle = b"\0" * 60 + b"BOOKMOBI" + b"\0" * 200
    for name, fmt in (("a.azw3", "azw3"), ("b.mobi", "mobi"), ("c", "azw3")):
        (tmp_path / name).write_bytes(kindle)
        assert sniff(tmp_path / name) == (fmt, "book")
    fb2 = tmp_path / "d"
    fb2.write_text('<?xml version="1.0" encoding="utf-8"?>\n<FictionBook xmlns="x"><body/></FictionBook>')
    assert sniff(fb2) == ("fb2", "book")


def test_cant_open_kinds(tmp_path):
    (tmp_path / "scan").write_bytes(b"AT&TFORM\0\0\0\0DJVM" + b"\0" * 64)
    assert sniff(tmp_path / "scan") == (None, "cantopen")
    (tmp_path / "help.chm").write_bytes(b"ITSF" + b"\0" * 64)
    assert sniff(tmp_path / "help.chm") == (None, "cantopen")


def test_txt_only_when_allowed(tmp_path):
    (tmp_path / "notes.txt").write_text("Chapter one.\nIt was a dark night.")
    assert sniff(tmp_path / "notes.txt") == (None, "notbook")
    assert sniff(tmp_path / "notes.txt", allow_txt=True) == ("txt", "book")
    (tmp_path / "organize.py").write_text("import os\n")
    assert sniff(tmp_path / "organize.py", allow_txt=True) == (None, "notbook")


def test_hash_names():
    assert is_hash("9232114fcf5d3f3465bc97ca214596f0")
    assert not is_hash("Valor 003") and not is_hash("9232114fcf5d")


def test_a_damaged_archive_is_said_to_be_damaged(tmp_path, make_cbz):
    whole = make_cbz(tmp_path / "whole.cbz").read_bytes()
    cut = tmp_path / "cut.cbz"
    cut.write_bytes(whole[: len(whole) // 2])   # the end of the zip, where its list of files is, is gone
    assert sniff(cut) == (None, "damaged")


def test_a_cut_off_rar_is_damaged(tmp_path):
    p = tmp_path / "Valor 003.cbr"
    p.write_bytes(b"Rar!\x1a\x07\x00" + b"\x00" * 50)
    assert sniff(p) == (None, "damaged")


def test_a_rar_cut_off_part_way_is_damaged(tmp_path, monkeypatch):
    import rarfile

    class Info:
        def __init__(self, name, at, size):
            self.filename, self.header_offset, self.compress_size = name, at, size

    class Fake:
        def __init__(self, p): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def namelist(self): return ["001.jpg", "002.jpg"]
        def infolist(self): return [Info("001.jpg", 20, 100), Info("002.jpg", 140, 5000)]
    monkeypatch.setattr(rarfile, "RarFile", Fake)
    p = tmp_path / "Valor 003.cbr"
    p.write_bytes(b"Rar!\x1a\x07\x00" + b"\x00" * 1000)      # 1,007 bytes: the second page doesn't fit
    assert sniff(p) == (None, "damaged")
    p.write_bytes(b"Rar!\x1a\x07\x00" + b"\x00" * 6000)
    assert sniff(p) == ("cbr", "book")
