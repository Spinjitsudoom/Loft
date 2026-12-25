"""Reading the text on comic covers: an add-on the admin switches on in Library settings.

The reading engine (RapidOCR on ONNX Runtime, with its models) is about 100 MB, so it isn't part of
the server download. Switched on, Loft downloads the pack built for this system from the
`covertext-<n>` release on GitHub, checks it against the checksum below, and unpacks it into
<data dir>/addons/covertext-<n>/. Covers are read in a separate, low-priority process
(loft.covertext_worker), so the engine's memory goes away when it's idle and a crash can't take the
server down.
"""
from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import logging
import os
import platform
import queue
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from .config import Config

log = logging.getLogger(__name__)

COVERTEXT_PACK = 1
# The SHA-256 of each system's pack, as published on the covertext-<n> release.
PACK_SHA256: dict[str, str] = {}
REPO = "Spinjitsudoom/Loft"
MAX_PACK = 400 * 1024 * 1024
TIMEOUT = 60            # seconds for the engine to load, and for one cover
REST = 600              # after a worker fails, seconds before another is tried
IDLE = 300              # a worker with nothing to do for this long is stopped
HOSTS = ("github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com")


@dataclass
class Box:
    """A piece of text on the cover; corners as fractions of the picture's width and height."""
    text: str
    score: float
    x0: float
    y0: float
    x1: float
    y1: float


# ---------- which pack, and where ----------

def platform_key(system: str | None = None, machine: str | None = None) -> str | None:
    system = system or sys.platform
    machine = (machine or platform.machine()).lower()
    arch = {"x86_64": "x64", "amd64": "x64", "arm64": "arm64", "aarch64": "arm64"}.get(machine)
    if system == "win32" and arch == "x64":
        return "windows-x64"
    if system == "darwin" and arch == "arm64":
        return "macos-arm64"
    if system.startswith("linux") and arch:
        return f"linux-{arch}"
    return None


def pack_url(key: str) -> str:
    n = COVERTEXT_PACK
    return f"https://github.com/{REPO}/releases/download/covertext-{n}/loft-covertext-{n}-{key}.zip"


def _addons(cfg: Config) -> Path:
    return cfg.data_dir / "addons"


def pack_dir(cfg: Config) -> Path:
    return _addons(cfg) / f"covertext-{COVERTEXT_PACK}"


def _frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def _python_fits() -> bool:
    """Packs are built for Python 3.14: a standalone server always is; a source install may not be."""
    return sys.version_info[:2] == (3, 14)


def _libraries_here() -> bool:
    return all(importlib.util.find_spec(m) is not None for m in ("rapidocr", "onnxruntime"))


# ---------- state ----------

_lock = threading.Lock()
_install = {"running": False, "done": 0, "total": 0, "error": ""}
_worker_error = {"text": "", "at": 0.0}


def _reset() -> None:
    with _lock:
        _install.update(running=False, done=0, total=0, error="")
    _worker_error.update(text="", at=0.0)


def _uses_pack() -> bool:
    return _frozen() or _python_fits()


def state(cfg: Config) -> dict:
    """What Library settings shows: absent, downloading, ready, failed, outdated, unavailable, pip, broken."""
    with _lock:
        progress = dict(_install)
    out = {"state": "absent", "done": progress["done"], "total": progress["total"], "error": ""}
    if not _uses_pack():
        out["state"] = "ready" if _libraries_here() else "pip"
    elif progress["running"]:
        out["state"] = "downloading"
    elif pack_dir(cfg).is_dir():
        out["state"] = "ready"
    elif progress["error"]:
        out.update(state="failed", error=progress["error"])
    elif platform_key() is None or platform_key() not in PACK_SHA256:
        out["state"] = "unavailable"
    elif _addons(cfg).is_dir() and any(p.name.startswith("covertext-") for p in _addons(cfg).iterdir()):
        out["state"] = "outdated"
    if out["state"] == "ready" and _worker_error["text"] and time.monotonic() - _worker_error["at"] < REST:
        out.update(state="broken", error=f"Couldn’t start: {_worker_error['text']}")
    return out


# ---------- installing ----------

def _allowed(url: str) -> bool:
    parts = urlsplit(url or "")
    return parts.scheme == "https" and (parts.hostname or "").lower() in HOSTS


def _download(url: str, to: Path, progress) -> None:
    """Fetch the pack to `to`, calling progress(done, total) as it comes."""
    if not _allowed(url):
        raise ValueError("unexpected download address")
    from .updates import current_version
    req = urllib.request.Request(url, headers={"User-Agent": f"Loft/{current_version()} (cover text)"})
    with urllib.request.urlopen(req, timeout=30) as r, to.open("wb") as out:
        if not _allowed(r.geturl()):
            raise ValueError("the download moved somewhere unexpected")
        total = int(r.headers.get("Content-Length") or 0)
        if total > MAX_PACK:
            raise ValueError("the download is too big")
        done = 0
        while chunk := r.read(1 << 20):
            done += len(chunk)
            if done > MAX_PACK:
                raise ValueError("the download is too big")
            out.write(chunk)
            progress(done, total)


def _unpack(archive: Path, into: Path) -> None:
    with zipfile.ZipFile(archive) as z:
        for info in z.infolist():
            name = info.filename
            if name.startswith(("/", "\\")) or ".." in Path(name).parts or ":" in name:
                raise ValueError("the pack holds a file outside its folder")
        z.extractall(into)


def install_now(cfg: Config) -> None:
    """Download, check and unpack the pack; leaves nothing half-installed when anything goes wrong."""
    key = platform_key()
    expected = PACK_SHA256.get(key or "")
    with _lock:
        _install.update(running=True, done=0, total=0, error="")
    addons = _addons(cfg)
    part = addons / f".covertext-{COVERTEXT_PACK}.part"
    temp = addons / f".covertext-{COVERTEXT_PACK}.tmp"
    try:
        if not expected:
            raise ValueError("there’s no pack for this system")
        addons.mkdir(parents=True, exist_ok=True)

        def progress(done, total):
            with _lock:
                _install.update(done=done, total=total)
        _download(pack_url(key), part, progress)
        digest = hashlib.sha256()
        with part.open("rb") as f:
            while chunk := f.read(1 << 20):
                digest.update(chunk)
        if digest.hexdigest() != expected:
            raise ValueError("the download didn’t pass its check")
        shutil.rmtree(temp, ignore_errors=True)
        _unpack(part, temp)
        stop()
        shutil.rmtree(pack_dir(cfg), ignore_errors=True)
        temp.rename(pack_dir(cfg))
        for old in addons.iterdir():
            if old.name.startswith("covertext-") and old != pack_dir(cfg):
                shutil.rmtree(old, ignore_errors=True)
        _worker_error.update(text="", at=0.0)
        with _lock:
            _install.update(error="")
    except Exception as e:
        log.info("Cover-text pack not installed: %s", e)
        with _lock:
            _install.update(error=str(e) or type(e).__name__)
    finally:
        part.unlink(missing_ok=True)
        shutil.rmtree(temp, ignore_errors=True)
        with _lock:
            _install.update(running=False)


def install(cfg: Config) -> None:
    """install_now in the background (nothing happens if it's already downloading)."""
    with _lock:
        if _install["running"]:
            return
        _install.update(running=True, error="")
    threading.Thread(target=install_now, args=(cfg,), name="loft-covertext-install", daemon=True).start()


def remove(cfg: Config) -> None:
    stop()
    addons = _addons(cfg)
    if addons.is_dir():
        for p in addons.iterdir():
            if p.name.startswith(("covertext-", ".covertext-")):
                shutil.rmtree(p, ignore_errors=True)
    _reset()


# ---------- reading ----------

class _Worker:
    def __init__(self, proc: subprocess.Popen):
        self.proc = proc
        self.lines: queue.Queue = queue.Queue()
        self.used = time.monotonic()
        self.next_id = 0
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        for line in self.proc.stdout:
            self.lines.put(line)
        self.lines.put(None)

    def answer(self) -> dict:
        line = self.lines.get(timeout=TIMEOUT)
        if line is None:
            raise RuntimeError("the reader stopped")
        return json.loads(line)


_worker: _Worker | None = None
_worker_lock = threading.Lock()


def _command(folder: Path | None) -> list[str]:
    where = str(folder) if folder else ""
    if _frozen():
        return [sys.executable, "--cover-text-worker", where]
    return [sys.executable, "-m", "loft.covertext_worker", where]


def _spawn(folder: Path | None) -> _Worker:
    kwargs: dict = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x00004000 | 0x08000000    # below normal priority, no window
    else:
        kwargs["preexec_fn"] = lambda: os.nice(10)
    env = {k: v for k, v in os.environ.items() if not k.startswith("LOFT_")}   # nothing of Loft's settings
    proc = subprocess.Popen(_command(folder), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True, encoding="utf-8", env=env, **kwargs)
    worker = _Worker(proc)
    try:
        hello = worker.answer()
    except Exception as e:
        proc.kill()
        raise RuntimeError(f"the reader didn’t start ({e or 'it took too long'})") from e
    if not hello.get("ready"):
        proc.kill()
        raise RuntimeError(str(hello.get("error") or "the reader didn’t start"))
    return worker


def stop() -> None:
    global _worker
    with _worker_lock:
        if _worker is not None:
            try:
                _worker.proc.stdin.close()
                _worker.proc.wait(timeout=5)
            except Exception:
                _worker.proc.kill()
            _worker = None


def _idle_check() -> None:
    while True:
        time.sleep(60)
        with _worker_lock:
            idle = _worker is not None and time.monotonic() - _worker.used > IDLE
        if idle:
            stop()


threading.Thread(target=_idle_check, name="loft-covertext-idle", daemon=True).start()


def read(cfg: Config, image: bytes) -> list[Box] | None:
    """The text on a cover, or None (the add-on isn't ready, or its reader failed recently)."""
    global _worker
    if state(cfg)["state"] != "ready":
        return None
    folder = pack_dir(cfg) if _uses_pack() else None
    with _worker_lock:
        try:
            if _worker is None or _worker.proc.poll() is not None:
                _worker = _spawn(folder)
            _worker.next_id += 1
            rid = _worker.next_id
            _worker.proc.stdin.write(json.dumps({"id": rid, "image": base64.b64encode(image).decode()}) + "\n")
            _worker.proc.stdin.flush()
            reply = _worker.answer()
            _worker.used = time.monotonic()
        except Exception as e:
            log.info("Cover text reader failed: %s", e)
            if _worker is not None:
                _worker.proc.kill()
            _worker = None
            _worker_error.update(text=str(e) or type(e).__name__, at=time.monotonic())
            return None
    if reply.get("id") != rid or "boxes" not in reply:
        return None
    return [Box(str(t), float(s), float(a), float(b), float(c), float(d)) for t, s, a, b, c, d in reply["boxes"]]
