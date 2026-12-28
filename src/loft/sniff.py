"""What a file really is, from its first bytes. Files dropped in the inbox are often named by a hash,
or carry the wrong extension (a .cbr that is really a zip), so the content decides."""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

from .formats import BOOK_FORMATS

HASH = re.compile(r"^[0-9a-f]{32}$", re.I)
IMAGES = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".avif", ".jxl")
KINDLE = ("mobi", "azw", "azw3")
CANT_OPEN = (b"AT&TFORM", b"ITOLITLS", b"ITSF")   # DjVu, Microsoft Reader (LIT), compiled help (CHM)


def is_hash(text: str) -> bool:
    """A name that is only a 32-character hash, as torrent batches name their files."""
    return bool(HASH.match(text or ""))


def _mostly_images(names: list[str]) -> bool:
    files = [n for n in names if not n.endswith("/") and "__MACOSX" not in n and not Path(n).name.startswith(".")]
    if not files:
        return False
    pictures = sum(n.lower().endswith(IMAGES) for n in files)
    return pictures >= 1 and pictures * 2 >= len(files)


def _zip_kind(path: Path) -> str | None:
    """"epub", "cbz", None (a zip of something else) or "damaged" (a zip that can't be read)."""
    try:
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            if "mimetype" in names and z.read("mimetype")[:40].strip() == b"application/epub+zip":
                return "epub"
    except zipfile.BadZipFile:
        return "damaged"
    except (OSError, KeyError, RuntimeError):
        return None
    return "cbz" if _mostly_images(names) else None


def _listed(path: Path, opener, tool_missing: tuple = ()) -> list[str] | str | None:
    """The archive's member names; None when the tool to read it is missing; "damaged" when it can't
    be read (cut off, or not really that kind)."""
    try:
        with opener(path) as a:
            return a.getnames() if hasattr(a, "getnames") else a.namelist()
    except tool_missing:
        return None
    except Exception:
        return "damaged"


def _rar_whole(path: Path, rarfile) -> bool:
    """Whether every member's packed data fits inside the file (a cut-off download lists its first
    pages but ends early)."""
    try:
        size = path.stat().st_size
        with rarfile.RarFile(path) as a:
            return all((i.header_offset or 0) + (i.compress_size or 0) <= size for i in a.infolist())
    except Exception:
        return False


def sniff(path: Path, allow_txt: bool = False) -> tuple[str | None, str]:
    """(format, kind): kind is "book" (format is one Loft reads), "cantopen" (a known book kind Loft
    can't open yet), "damaged" (an archive that can't be read) or "notbook". The extension is only a
    tie-breaker (Kindle) or for text."""
    ext = path.suffix.lower().lstrip(".")
    try:
        with open(path, "rb") as f:
            head = f.read(4096)
    except OSError:
        return None, "notbook"
    if head.startswith(b"%PDF"):
        return "pdf", "book"
    if head.startswith(b"PK"):
        fmt = _zip_kind(path)
        if fmt == "damaged":
            return None, "damaged"
        return (fmt, "book") if fmt else (None, "notbook")
    if head.startswith(b"Rar!"):
        from .comics import rar
        rarfile = rar()
        names = _listed(path, rarfile.RarFile, (rarfile.RarCannotExec,))
        if names == "damaged" or names == [] or (names and not _rar_whole(path, rarfile)):
            return None, "damaged"
        if names is None:
            return ("cbr", "book") if ext in ("cbr", "rar") else (None, "notbook")
        return ("cbr", "book") if _mostly_images(names) else (None, "notbook")
    if head.startswith(b"7z\xbc\xaf\x27\x1c"):
        import py7zr
        names = _listed(path, lambda p: py7zr.SevenZipFile(p, "r"))
        if names == "damaged":
            return None, "damaged"
        if names is None:
            return ("cb7", "book") if ext in ("cb7", "7z") else (None, "notbook")
        return ("cb7", "book") if _mostly_images(names) else (None, "notbook")
    if head[60:68] == b"BOOKMOBI":
        return (ext if ext in KINDLE else "azw3"), "book"
    if any(head.startswith(m) for m in CANT_OPEN):
        return None, "cantopen"
    if b"<FictionBook" in head[:1024]:
        return "fb2", "book"
    if ext == "txt" and allow_txt and BOOK_FORMATS.get("txt") and b"\0" not in head:
        return "txt", "book"
    return None, "notbook"
