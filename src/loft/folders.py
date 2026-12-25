"""The folder picker's listing: the server's folder names, for admins choosing a folder.

Only folder names are shown, never files. Hidden folders are listed too (the owner's call:
Loft can scan them)."""
from __future__ import annotations

import os
import string
from pathlib import Path

from . import libsettings
from .config import Config

CANT_OPEN = "Loft can’t open this folder."
# Usual places other drives are mounted on Linux and macOS.
MOUNT_ROOTS = ("/mnt", "/media", "/run/media", "/var/mnt", "/Volumes")


def _home() -> Path:
    return Path(os.path.expanduser("~"))


def _drives() -> list[dict]:
    if os.name == "nt":
        found = []
        for letter in string.ascii_uppercase:
            root = f"{letter}:\\"
            if os.path.isdir(root):
                found.append({"label": f"{letter}:", "path": root})
        return found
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


def listing(cfg: Config, path: str = "") -> dict:
    """The folders inside `path` (the home folder when empty). ValueError carries a plain message."""
    path = (path or "").strip()
    folder = _home() if not path else Path(path)
    if not folder.is_absolute():
        raise ValueError("Give the whole path, starting from a drive or /.")
    try:
        if not folder.exists():
            raise ValueError("There’s no folder there.")
        if not folder.is_dir():
            raise ValueError("That’s a file, not a folder.")
        names = []
        for entry in folder.iterdir():
            try:
                if entry.is_dir():
                    names.append(entry.name)
            except OSError:
                continue
    except PermissionError:
        raise ValueError(CANT_OPEN) from None
    except OSError:
        raise ValueError(CANT_OPEN) from None
    parent = folder.parent
    return {
        "path": str(folder),
        "parent": None if parent == folder else str(parent),
        "folders": sorted(names, key=lambda n: (n.casefold(), n)),
        "places": places(cfg),
        "books": _books(cfg),
    }
