"""Comic archives (CBZ, CBR, CB7): a folder of page images in a zip, rar or 7z file.

The archive type is read from the file's first bytes, not its extension: CBZ files that are really
RAR (and the other way round) are common. RAR needs a tool on the server (unrar, unar, 7z or bsdtar);
on Windows, its own tar (bsdtar under another name) is used when none of those is installed.
"""

from __future__ import annotations

import os
import posixpath
import re
import shutil
import sys
import zipfile
from pathlib import Path

IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp")
MAX_PAGE_BYTES = 200 * 1024 * 1024  # one page image; anything bigger isn't a comic page
SIGNATURES = {b"PK\x03\x04": "zip", b"Rar!\x1a\x07": "rar", b"7z\xbc\xaf\x27\x1c": "7z"}


class ComicError(Exception):
    pass


_rar_ready = False
RAR_TOOLS = ("unrar", "unar", "7z", "7zz", "bsdtar")
TAR_PATTERN = re.compile(r"([\\*?\[\]])")


def rar():
    """The rarfile module, set up once. rarfile only finds tools on PATH, which on Windows usually
    holds none: use WinRAR's or 7-Zip's from Program Files, else Windows' own tar (bsdtar)."""
    global _rar_ready
    import rarfile
    if not _rar_ready:
        _rar_ready = True
        if sys.platform == "win32" and not any(shutil.which(t) for t in RAR_TOOLS):
            _windows_rar(rarfile)
    return rarfile


def rar_tool() -> str:
    """The program that unpacks RAR comics here; "" if there's none."""
    try:
        return rar().tool_setup().get_cmdline("check_cmd", None)[0]
    except Exception:
        return ""


def _windows_rar(rarfile) -> None:
    folders = [os.environ.get(k) for k in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432")]
    for folder in filter(None, folders):
        unrar = Path(folder) / "WinRAR" / "UnRAR.exe"
        if unrar.is_file():
            rarfile.UNRAR_TOOL = str(unrar)
            rarfile.CURRENT_SETUP = None
            return
    for folder in filter(None, folders):
        seven = Path(folder) / "7-Zip" / "7z.exe"
        if seven.is_file():
            rarfile.SEVENZIP_TOOL = str(seven)
            rarfile.CURRENT_SETUP = None
            return
    tar = Path(os.environ.get("SystemRoot") or r"C:\Windows") / "System32" / "tar.exe"
    if tar.is_file():
        rarfile.BSDTAR_TOOL = str(tar)

        class WindowsTar(rarfile.ToolSetup):
            """tar reads the member's name as a pattern, with forward slashes."""
            def open_cmdline(self, pwd, rarfn, filefn=None):
                cmd = [str(tar), "-x", "--to-stdout", "-f", rarfn]
                if filefn:
                    cmd.append(TAR_PATTERN.sub(r"\\\1", filefn.replace("\\", "/")))
                return cmd

        rarfile.CURRENT_SETUP = WindowsTar(rarfile.BSDTAR_CONFIG)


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
        with rar().RarFile(path) as z:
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
            with rar().RarFile(path) as z:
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
