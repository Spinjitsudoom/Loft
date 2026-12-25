"""Comic archives (CBZ, CBR, CB7): a folder of page images in a zip, rar or 7z file.

The archive type is read from the file's first bytes, not its extension: CBZ files that are really
RAR (and the other way round) are common. RAR needs a tool on the server (unrar, unar, 7z or bsdtar).
"""

from __future__ import annotations

import posixpath
import re
import zipfile
from pathlib import Path

IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp")
MAX_PAGE_BYTES = 200 * 1024 * 1024  # one page image; anything bigger isn't a comic page
SIGNATURES = {b"PK\x03\x04": "zip", b"Rar!\x1a\x07": "rar", b"7z\xbc\xaf\x27\x1c": "7z"}


class ComicError(Exception):
    pass


def natural_key(name: str) -> list:
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", name)]


def archive_kind(path: Path) -> str | None:
    try:
        with open(path, "rb") as f:
            head = f.read(8)
    except OSError:
        return None
    return next((kind for sig, kind in SIGNATURES.items() if head.startswith(sig)), None)


def _is_page(name: str) -> bool:
    base = posixpath.basename(name)
    return (name.lower().endswith(IMAGE_EXTS) and not base.startswith(".")
            and "__macosx/" not in name.lower())


def _names(path: Path, kind: str | None) -> list[str]:
    if kind == "zip":
        with zipfile.ZipFile(path) as z:
            return [i.filename for i in z.infolist() if not i.is_dir()]
    if kind == "7z":
        import py7zr
        with py7zr.SevenZipFile(path) as z:
            return [i.filename for i in z.list() if not i.is_directory]
    if kind == "rar":
        import rarfile
        with rarfile.RarFile(path) as z:
            return [i.filename for i in z.infolist() if not i.is_dir()]
    raise ComicError(f"{path.name} isn't a comic archive")


def member_names(path: Path) -> list[str]:
    """Every file in the archive."""
    return _names(path, archive_kind(path))


def page_names(path: Path) -> list[str]:
    """The page images, in reading order."""
    try:
        names = _names(path, archive_kind(path))
    except ComicError:
        raise
    except Exception as e:  # zipfile, py7zr and rarfile raise their own kinds
        raise ComicError(f"Couldn't read {path.name}: {e}") from e
    return sorted((n for n in names if _is_page(n)), key=natural_key)


def read_member(path: Path, name: str) -> bytes:
    kind = archive_kind(path)
    try:
        if kind == "zip":
            with zipfile.ZipFile(path) as z:
                return z.read(name)
        if kind == "7z":
            import py7zr
            from py7zr.io import BytesIOFactory
            factory = BytesIOFactory(MAX_PAGE_BYTES)
            with py7zr.SevenZipFile(path) as z:
                z.extract(targets=[name], factory=factory)
            product = factory.products[name]
            product.seek(0)
            return product.read()
        if kind == "rar":
            import rarfile
            with rarfile.RarFile(path) as z:
                return z.read(name)
    except Exception as e:
        raise ComicError(f"Couldn't read page {name} of {path.name}: {e}") from e
    raise ComicError(f"{path.name} isn't a comic archive")


COVER_NAMES = re.compile(r"cover|^(fc|0+)$", re.I)
NOT_FRONT = re.compile(r"back|variant|alt|rear|inside|inner|\bbc\b|\bifc\b|\bibc\b", re.I)
NOT_COVER = re.compile(r"(?<![a-z])(credit|scan|tag|dcp|pyrate|zone|empire)", re.I)   # in the picture's own name
SMALLEST_COVER = 20 * 1024


def cover_page(path: Path) -> str | None:
    """The page that is the comic's cover, for matching it: one named as the cover, else the first of
    the first three pages that isn't a scanner's credit page or a tiny picture. None if there's none."""
    pages = page_names(path)
    for name in pages[:3]:
        stem = posixpath.splitext(posixpath.basename(name))[0]
        if COVER_NAMES.search(stem) and not NOT_FRONT.search(stem):
            return name
    for name in pages[:3]:
        if NOT_COVER.search(posixpath.basename(name)):
            continue
        try:
            if len(read_member(path, name)) < SMALLEST_COVER:
                continue
        except Exception:
            continue
        return name
    return None
