"""The folder picker's listing: the server's folder names, for admins choosing a folder.

Only folder names are shown, never files. Hidden folders are listed too (the owner's call:
Loft can scan them)."""
from __future__ import annotations

import asyncio
import os
import string
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import libsettings
from .config import Config

CANT_OPEN = "Loft can’t open this folder."
# A listing that takes longer than this (a dead network mount) gives up. It runs on its own few
# threads, so a stuck listing can't hold up the rest of Loft.
TIMEOUT = 10.0
_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="loft-folders")
# Usual places other drives are mounted on Linux and macOS.
MOUNT_ROOTS = ("/mnt", "/media", "/run/media", "/var/mnt", "/Volumes")


def _home() -> Path:
    return Path(os.path.expanduser("~"))


def _drives(windows: bool | None = None) -> list[dict]:
    if windows is None:
        windows = os.name == "nt"
    if windows:
        # listdrives() names the drives without touching them, so a disconnected network drive
        # can't stall the picker.
        letters = os.listdrives() if hasattr(os, "listdrives") else [
            f"{c}:\\" for c in string.ascii_uppercase if os.path.isdir(f"{c}:\\")]
        return [{"label": d.rstrip("\\/"), "path": d} for d in letters]
    found = [{"label": "/", "path": "/"}]
    if Path("/.dockerenv").exists() and Path("/books").is_dir():
        found.append({"label": "/books", "path": "/books"})
    for root in MOUNT_ROOTS:
        if os.path.isdir(root):
            found.append({"label": root, "path": root})
    return found


def _books(cfg: Config) -> list[str]:
    return [str(d) for d in libsettings.get_library(cfg)["books_dirs"]]


def places(cfg: Config) -> list[dict]:
    """Shortcuts: home, the books folders, then the drives."""
    out = [{"label": "Home", "path": str(_home())}]
    out += [{"label": Path(d).name or d, "path": d} for d in _books(cfg)]
    seen, unique = set(), []
    for p in out + _drives():
        if p["path"] not in seen:
            seen.add(p["path"])
            unique.append(p)
    return unique


def _folder_names(folder: Path) -> list[str]:
    names = []
    # scandir knows which entries are folders without a stat per entry (fast on network shares).
    with os.scandir(folder) as entries:
        for entry in entries:
            try:
                if not entry.is_dir():
                    continue
                entry.name.encode("utf-8")   # a name that isn't valid text can't be shown or sent
            except (OSError, UnicodeEncodeError):
                continue
            names.append(entry.name)
    return sorted(names, key=lambda n: (n.casefold(), n))


def _list(cfg: Config, folder: Path) -> dict:
    try:
        if not folder.exists():
            raise ValueError("There’s no folder there.")
        if not folder.is_dir():
            raise ValueError("That’s a file, not a folder.")
        names = _folder_names(folder)
    except OSError:
        raise ValueError(CANT_OPEN) from None
    parent = folder.parent
    return {
        "path": str(folder),
        "parent": None if parent == folder else str(parent),
        "folders": names,
        "places": places(cfg),
        "books": _books(cfg),
    }


def listing(cfg: Config, path: str = "") -> dict:
    """The folders inside `path`. Empty means the home folder, or (when that can't be read, as in
    Docker) the first books folder, then the drive's root. ValueError carries a plain message."""
    path = (path or "").strip()
    if not path:
        for start in (_home(), *map(Path, _books(cfg)), Path(Path.cwd().anchor or "/")):
            try:
                return _list(cfg, start)
            except ValueError:
                continue
        raise ValueError(CANT_OPEN)
    folder = Path(path)
    if not folder.is_absolute():
        raise ValueError("Give the whole path, starting from a drive or /.")
    return _list(cfg, folder)


async def listing_soon(cfg: Config, path: str = "") -> dict:
    """listing() on the picker's own threads, giving up after TIMEOUT seconds."""
    job = asyncio.get_running_loop().run_in_executor(_POOL, listing, cfg, path)
    try:
        return await asyncio.wait_for(job, TIMEOUT)
    except TimeoutError:
        raise ValueError(CANT_OPEN) from None
