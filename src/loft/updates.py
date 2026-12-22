"""Keeping Loft up to date.

Once a day (while the admin leaves "Check for new versions" on) the server asks GitHub for Loft's
newest release. The standalone server (packaging/build_server.py) then downloads the copy built
for this system, checks it against the release's SHA256SUMS.txt, unpacks it next to itself, and
tells the admins it's ready. Nothing changes until an admin chooses Restart to update: then the
new folder takes the old one's place (the old one is kept beside it as "<name>.previous") and
Loft starts again from it. On Windows a copy installed with the setup is updated by the next setup
instead, run silently, so Windows' list of installed apps stays right: Loft starts it and keeps
running, and the setup closes Loft, installs over it and starts it again (writing what it did to
%LOCALAPPDATA%\\Loft\\update-setup.log). Loft installed any other way (Docker, from source) is only told a new
version is out, since it's updated the way it was installed.

Only Loft's own release address is asked, and nothing about the library is sent.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

from . import activity
from .config import Config
from .db import session

log = logging.getLogger(__name__)

REPO = "Spinjitsudoom/Loft"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
DOWNLOAD_HOSTS = ("https://github.com/", "https://objects.githubusercontent.com/")
KEY = "updates"                 # what's known about the newest release, in the meta table
EVERY = 6 * 3600                # how often to ask
TIMEOUT = 30
MAX_JSON = 2_000_000
MAX_ARCHIVE = 400_000_000
PROGRAM = "loft-server.exe" if sys.platform == "win32" else "loft-server"
TRAY = "Loft Server.exe"        # on Windows, what runs the server hidden (packaging/windows/tray.py)
UPDATING = 75                   # the exit code that tells the tray the server stopped to be updated
BREAKAWAY = 0x01000000         # CREATE_BREAKAWAY_FROM_JOB: the setup outlives whatever started Loft
DETACHED = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
VERSION = re.compile(r"^v?(\d{1,4})\.(\d{1,4})\.(\d{1,6})(?:[-.]?(?:test|rc|dev)(\d{1,4}))?$")  # 0.2.1-test1 < 0.2.1
NIGHT = range(2, 6)             # hours (server clock) an update may install itself in
PATIENCE = 3 * 86400            # after this long without a quiet night, any quiet half hour
RETRY = 20 * 3600               # after an unattended install that didn't take, wait this long

SOURCE = Path(__file__).resolve().parents[2]  # Loft's source folder, when it runs from a git checkout
_lock = threading.Lock()        # one check or download at a time


def latest_url() -> str:
    # LOFT_UPDATES_URL lets the tests stand in for GitHub.
    return os.environ.get("LOFT_UPDATES_URL") or LATEST


def current_version() -> str:
    from importlib.metadata import PackageNotFoundError, version
    try:
        return version("loft")
    except PackageNotFoundError:
        return "0.0.0"


def parse(text: str) -> tuple | None:
    """(major, minor, patch, rank): a test build ("0.2.1-test1") comes before its release."""
    m = VERSION.match(str(text or "").strip())
    if not m:
        return None
    return (int(m[1]), int(m[2]), int(m[3]), (0, int(m[4])) if m[4] else (1, 0))


def newer(candidate: str, than: str) -> bool:
    a, b = parse(candidate), parse(than)
    return bool(a and b and a > b)


def system() -> tuple[str, str]:
    name = {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")
    machine = platform.machine().lower()
    arch = {"x86_64": "x64", "amd64": "x64", "arm64": "arm64", "aarch64": "arm64"}.get(machine, machine)
    return name, arch


def asset_name(version: str) -> str:
    name, arch = system()
    if by_setup():
        return f"loft-server-{version}-{name}-{arch}-setup.exe"
    return f"loft-server-{version}-{name}-{arch}.{'tar.gz' if name == 'linux' else 'zip'}"


def install_dir() -> Path | None:
    """The standalone server's folder, or None when Loft runs some other way."""
    if not getattr(sys, "frozen", False) and not os.environ.get("LOFT_UPDATES_INSTALL"):
        return None
    return Path(os.environ.get("LOFT_UPDATES_INSTALL") or Path(sys.executable).parent).resolve()


def by_setup() -> bool:
    """Whether this copy was installed on Windows with the setup (which leaves its uninstaller here)."""
    home = install_dir()
    return bool(sys.platform == "win32" and home and (home / "unins000.exe").is_file())


def install_kind() -> str:
    """How this copy was installed, which decides how it updates: "setup" (Windows setup), "folder"
    (the standalone server, swapped in), "git" (a source checkout: git pull, only when asked) or
    "other" (Docker and the rest: only told)."""
    if by_setup():
        return "setup"
    if can_install():
        return "folder"
    if not install_dir() and (SOURCE / ".git").exists() and shutil.which("git"):
        return "git"
    return "other"


def can_install() -> bool:
    """Whether this copy can replace itself: it's the standalone server and may write beside itself."""
    home = install_dir()
    return bool(home and os.access(home, os.W_OK) and os.access(home.parent, os.W_OK))


def staging_dir(version: str) -> Path:
    home = install_dir()
    return home.parent / f".{home.name}.update-{version}"


def _staged(version: str) -> Path:
    """What a finished download leaves: the next setup, or the new server unpacked."""
    stage = staging_dir(version)
    return stage / asset_name(version) if by_setup() else stage / PROGRAM


# ---------- the quiet clock: whether anyone is using Loft ----------

QUIET = 30 * 60                 # this long without use and an update may install itself
POLLS = frozenset({("GET", "/api/notifications"), ("GET", "/api/ping"),
                   ("GET", "/api/status"), ("GET", "/api/updates")})  # what an idle open tab keeps asking
BOOK_PAGE_POLL = re.compile(r"^/api/books/\d+/discussion$")  # a book page left open asks every 10 s
_last_used = time.time()        # a server that has just started counts as just used


def used(method: str, path: str, now: float | None = None) -> None:
    """Note a request; the background polls of a page left open don't count."""
    global _last_used
    method = method.upper()
    if (method, path) not in POLLS and not (method == "GET" and BOOK_PAGE_POLL.match(path)):
        _last_used = time.time() if now is None else now


def quiet_for(now: float | None = None) -> float:
    """Seconds since anyone last used Loft."""
    return (time.time() if now is None else now) - _last_used


# ---------- what's known ----------

def _load(cfg: Config) -> dict:
    with session(cfg.db_path) as con:
        row = con.execute("SELECT value FROM meta WHERE key = ?", (KEY,)).fetchone()
    try:
        value = json.loads(row["value"]) if row else {}
    except ValueError:
        value = {}
    return value if isinstance(value, dict) else {}


def _save(cfg: Config, **changes) -> dict:
    state = {**_load(cfg), **changes}
    with session(cfg.db_path) as con:
        con.execute("INSERT INTO meta(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (KEY, json.dumps(state)))
    return state


def status(cfg: Config) -> dict:
    state = _load(cfg)
    current = current_version()
    latest = state.get("latest") or ""
    is_newer = newer(latest, current)
    how = install_kind()
    if how == "git":
        ready = is_newer
    else:
        ready = bool(is_newer and state.get("ready") == latest and can_install() and _staged(latest).is_file())
    return {
        "how": how,
        "current": current,
        "latest": latest if is_newer else current,
        "newer": is_newer,
        "notes_url": state.get("notes_url", "") if is_newer else "",
        "notes": release_notes(state.get("notes"), current, latest) if is_newer else [],
        "can_install": how != "other",
        "downloading": bool(is_newer and state.get("downloading")),
        "ready": ready,
        "checked_at": state.get("checked_at"),
        "error": state.get("error", ""),
    }


# ---------- asking and downloading ----------

def _get(url: str, limit: int) -> bytes:
    request = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json",
                                                   "User-Agent": f"Loft/{current_version()} (update check)"})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("response too big")
    return data


def _download(url: str, to: Path) -> None:
    if not (url.startswith(DOWNLOAD_HOSTS) or os.environ.get("LOFT_UPDATES_URL")):
        raise ValueError("unexpected download address")
    request = urllib.request.Request(url, headers={"User-Agent": f"Loft/{current_version()} (update)"})
    size = 0
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response, to.open("wb") as out:
        while chunk := response.read(1 << 20):
            size += len(chunk)
            if size > MAX_ARCHIVE:
                raise ValueError("download too big")
            out.write(chunk)


def _sums(text: str) -> dict[str, str]:
    """SHA256SUMS.txt: "<hash>  <name>" per line."""
    found = {}
    for line in text.splitlines():
        parts = line.strip().split()
        if len(parts) == 2 and re.fullmatch(r"[0-9a-f]{64}", parts[0]):
            found[parts[1].lstrip("*")] = parts[0]
    return found


def check(cfg: Config, download: bool = True) -> dict:
    """Ask for the newest release; when it's newer and this copy can install it, fetch it too."""
    with _lock:
        try:
            release = json.loads(_get(latest_url(), MAX_JSON))
            version = str(release.get("tag_name", "")).lstrip("v")
            if release.get("draft") or release.get("prerelease") or not parse(version):
                raise ValueError("no usable release")
            assets = {a.get("name"): a.get("browser_download_url", "") for a in release.get("assets") or []
                      if isinstance(a, dict)}
            state = _save(cfg, checked_at=time.time(), latest=version, error="",
                          notes_url=str(release.get("html_url", "")), assets=assets,
                          notes=_fetch_notes(assets, version))
        except Exception as e:  # offline, GitHub busy: try again tomorrow
            log.info("Update check failed: %s", e)
            _save(cfg, checked_at=time.time(), error="Loft couldn’t reach GitHub to check for a new version.")
            return status(cfg)

        current = current_version()
        if not newer(version, current):
            return status(cfg)
        if download and can_install() and state.get("ready") != version:
            _save(cfg, downloading=True)
            try:
                _fetch(version, state["assets"])
                _save(cfg, ready=version, ready_at=time.time(), downloading=False)
                activity.note(cfg, "loft.update_ready", f"downloaded Loft {version}")
            except Exception as e:
                log.warning("Downloading Loft %s failed: %s", version, e)
                _save(cfg, downloading=False, error=f"Loft {version} couldn’t be downloaded; it will try again later.")
        if download or not can_install():  # otherwise the download that follows tells them (git: nothing to download)
            _tell_admins(cfg, version)
        return status(cfg)


def release_notes(notes, after: str, upto: str) -> list[dict]:
    """The entries of a whatsnew.json (src/loft/web/whatsnew.json, attached to every release) for
    the versions after `after` up to `upto`, newest first. A fix is its text, or {"text", "admin"}
    for one only admins would notice, like "new" items. Anything that isn't a proper entry is
    left out: the notes are only shown, never needed."""
    def ok(n) -> bool:
        return (isinstance(n, dict) and isinstance(n.get("version"), str) and parse(n["version"]) is not None
                and isinstance(n.get("new", []), list) and isinstance(n.get("fixed", []), list)
                and all(isinstance(i, dict) and isinstance(i.get("title"), str) and isinstance(i.get("text"), str)
                        for i in n.get("new", []))
                and all(isinstance(f, str) or (isinstance(f, dict) and isinstance(f.get("text"), str))
                        for f in n.get("fixed", [])))
    if not isinstance(notes, list):
        return []
    return [n for n in notes if ok(n) and newer(n["version"], after) and not newer(n["version"], upto)]


def _fetch_notes(assets: dict[str, str], version: str) -> list[dict]:
    """The released version's "What's new", to show before it's installed. Never stops a check."""
    url = assets.get("whatsnew.json")
    if not url:
        return []
    try:
        return release_notes(json.loads(_get(url, MAX_JSON)), current_version(), version)
    except Exception as e:
        log.info("Couldn’t read Loft %s’s notes: %s", version, e)
        return []


def _fetch(version: str, assets: dict[str, str]) -> None:
    name = asset_name(version)
    if name not in assets or "SHA256SUMS.txt" not in assets:
        raise ValueError(f"the release has no {name}")
    expected = _sums(_get(assets["SHA256SUMS.txt"], MAX_JSON).decode("utf-8", "replace")).get(name)
    if not expected:
        raise ValueError(f"SHA256SUMS.txt doesn't list {name}")
    stage = staging_dir(version)
    for old in stage.parent.glob(f".{install_dir().name}.update-*"):  # an earlier download nobody installed
        shutil.rmtree(old, ignore_errors=True)
    stage.mkdir(parents=True)
    archive = stage / name
    try:
        _download(assets[name], archive)
        digest = hashlib.sha256()
        with archive.open("rb") as f:
            while chunk := f.read(1 << 20):
                digest.update(chunk)
        if digest.hexdigest() != expected:
            raise ValueError("the download doesn't match its checksum")
        if by_setup():
            return  # the setup itself is what's run
        unpacked = stage / "unpacked"
        unpack(archive, unpacked)
        archive.unlink()
        top = [p for p in unpacked.iterdir()]
        root = top[0] if len(top) == 1 and top[0].is_dir() else unpacked
        if not (root / PROGRAM).is_file():
            raise ValueError("the download has no server in it")
        for item in root.iterdir():
            item.rename(stage / item.name)
        shutil.rmtree(unpacked)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise


def unpack(archive: Path, into: Path) -> None:
    """Unpack a release archive, keeping execute bits and symlinks (macOS needs both) but never
    writing outside `into`."""
    into.mkdir(parents=True, exist_ok=True)
    base = into.resolve()
    if archive.name.endswith(".tar.gz"):
        with tarfile.open(archive) as tar:
            tar.extractall(into, filter="data")
        return
    with zipfile.ZipFile(archive) as z:
        for info in z.infolist():
            target = (into / info.filename).resolve()
            if target != base and base not in target.parents:
                raise ValueError("unsafe path in the download")
            mode = info.external_attr >> 16
            if stat.S_ISLNK(mode):
                link = z.read(info).decode()
                if os.path.isabs(link) or base not in (target.parent / link).resolve().parents:
                    raise ValueError("unsafe link in the download")
                target.parent.mkdir(parents=True, exist_ok=True)
                os.symlink(link, target)
            elif info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(info) as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
                if mode & 0o777:
                    target.chmod(mode & 0o755)


def _tell_admins(cfg: Config, version: str) -> None:
    """Once per version: "ready to install" when it can be, else "is out"."""
    from .notifications import admins, notify
    state = _load(cfg)
    ready = status(cfg)["ready"]
    said = state.get("told") or {}
    kind = "ready" if ready else "out"
    if said.get(version) in (kind, "ready"):
        return
    from .libsettings import get_library
    if not ready:
        text = f"Loft {version} is out"
    elif install_kind() == "git":
        text = f"Loft {version} is out: update this copy in Library settings"
    elif get_library(cfg)["auto_install"]:
        text = f"Loft {version} is ready: it installs itself tonight, or restart to update in Library settings"
    else:
        text = f"Loft {version} is ready to install: restart to update in Library settings"
    with session(cfg.db_path) as con:
        notify(con, admins(con), "update", text, "#/admin")
    _save(cfg, told={**said, version: kind})


# ---------- installing ----------

def install(cfg: Config, by=None) -> str:
    """Swap the downloaded version in and start it. Returns the version; the restart happens a
    moment later, so the answer reaches the admin first. Raises LookupError when nothing is ready.
    `by` is the admin who chose it: the activity log names them once the update is under way."""
    now = status(cfg)
    if not now["ready"]:
        raise LookupError("No new version is downloaded and ready")
    version = now["latest"]

    def installed() -> None:
        if by is None:
            activity.note(cfg, "loft.update_installed", f"installed Loft {version} by itself")
        else:
            activity.note(cfg, "loft.update_installed", f"restarted into Loft {version}",
                          user_id=by.id, user_name=by.username)
    if install_kind() == "git":
        _update_git(version, installed, restart=lambda: threading.Timer(0.5, _restart_in_place).start())
        return version
    threading.Timer(0.5, _restart_into, (version, installed)).start()
    return version


def _update_git(version: str, installed=lambda: None, restart=None) -> None:
    """A source copy: pull the new code (only when it has no changes of its own), bring the Python
    environment up to date, and restart as the same process. When it can't, raises ValueError with
    the copy as it was (a pull whose packages couldn't be installed is undone) and Loft running on."""
    quiet = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}  # never wait for a password nobody will type

    def git(*args: str) -> str:
        try:
            out = subprocess.run(["git", "-C", str(SOURCE), *args], capture_output=True, text=True,
                                 timeout=120, stdin=subprocess.DEVNULL, env=quiet)
        except subprocess.TimeoutExpired:
            raise ValueError(f"git {args[0]} took too long") from None
        if out.returncode != 0:
            raise ValueError(f"git {args[0]} failed: {(out.stderr or out.stdout).strip()[:300]}")
        return out.stdout

    if git("status", "--porcelain", "--untracked-files=no").strip():
        raise ValueError("This copy has changes of its own, so it isn’t updated. Commit or undo them first.")
    before = git("rev-parse", "HEAD").strip()
    git("pull", "--ff-only")
    if git("rev-parse", "HEAD").strip() == before:
        raise ValueError(f"This copy’s branch doesn’t have Loft {version} yet, so nothing changed.")
    try:
        _sync_packages()
    except ValueError:
        git("reset", "--keep", before)   # back to the code that matches the packages
        raise
    log.warning("Pulled Loft %s; restarting", version)
    installed()
    (restart or _restart_in_place)()


def _sync_packages() -> None:
    """Bring the running Python environment up to date with the pulled uv.lock."""
    uv = shutil.which("uv")
    if not uv:
        raise ValueError("Loft couldn’t update its Python packages: uv isn’t on this server’s PATH.")
    env = {**os.environ, "UV_PROJECT_ENVIRONMENT": sys.prefix, "UV_LINK_MODE": "copy"}
    try:
        out = subprocess.run([uv, "sync", "--frozen", "--no-dev"], cwd=str(SOURCE), env=env,
                             capture_output=True, text=True, timeout=600, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise ValueError("Loft couldn’t update its Python packages: uv sync took too long.") from None
    if out.returncode != 0:
        raise ValueError(f"Loft couldn’t update its Python packages: {(out.stderr or out.stdout).strip()[:300]}")


def _restart_in_place() -> None:
    """Run this server again from the start as the same process, so whatever watches it (systemd,
    a terminal) keeps watching. The listening socket closes on exec."""
    _flush_logs()
    if os.access(sys.argv[0], os.X_OK):
        os.execv(sys.argv[0], sys.argv)
    os.execv(sys.executable, [sys.executable, "-m", "loft", *sys.argv[1:]])


def _restart_into(version: str, installed=lambda: None) -> None:
    """`installed` is called once nothing can stop the update any more, just before Loft gives way."""
    home, stage = install_dir(), staging_dir(version)
    previous = home.with_name(home.name + ".previous")
    argv = [str(home / PROGRAM), *sys.argv[1:]]
    env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
    log.warning("Restarting into Loft %s", version)
    if sys.platform == "win32" and by_setup():
        _start_setup(version, env, installed)
        return
    if sys.platform == "win32":
        _restart_windows(home, stage, previous, argv, env, installed)
        return
    try:
        shutil.rmtree(previous, ignore_errors=True)
        here = Path.cwd().resolve() == home
        home.rename(previous)
        stage.rename(home)
        if (previous / "config.toml").is_file() and not (home / "config.toml").exists():
            shutil.copy2(previous / "config.toml", home / "config.toml")
        if here:
            os.chdir(home)
    except Exception:
        log.exception("Couldn’t put Loft %s in place", version)
        if not home.exists() and previous.exists():
            previous.rename(home)
        return
    installed()
    _flush_logs()
    os.execve(argv[0], argv, env)


def _start_setup(version: str, env: dict, installed=lambda: None) -> None:
    """Run the downloaded setup silently. It stops Loft (and the tray) itself, installs over it and
    starts the tray again, so Loft carries on until then; if the setup can't start, nothing stops."""
    setup = _staged(version)
    log_file = Path(os.environ.get("LOCALAPPDATA") or install_dir().parent) / "Loft" / "update-setup.log"
    log_file.parent.mkdir(parents=True, exist_ok=True)
    args = [str(setup), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", f"/LOG={log_file}"]
    env = {k: v for k, v in env.items() if k != "LOFT_TRAY_PID"}
    for flags in (DETACHED | BREAKAWAY, DETACHED):  # breaking away is refused inside some job objects
        try:
            subprocess.Popen(args, env=env, creationflags=flags, close_fds=True, cwd=str(setup.parent.parent))
            log.warning("Started the setup for Loft %s; it closes Loft and starts it again", version)
            installed()
            return
        except PermissionError:
            continue
        except OSError as e:
            log.error("Couldn’t start the setup for Loft %s: %s", version, e)
            return
    log.error("Couldn’t start the setup for Loft %s: Windows refused", version)


def _restart_windows(home: Path, stage: Path, previous: Path, argv: list[str], env: dict,
                     installed=lambda: None) -> None:
    # A running program's folder can't be moved on Windows: a small script waits for Loft to
    # stop, swaps the folders and starts the new one in a window of its own.
    script = home.parent / f".{home.name}.update.cmd"
    args = subprocess.list2cmdline(argv[1:])
    here = Path.cwd().resolve()
    cwd = home if here == home else here
    # Run by the tray (or the tray itself updating): wait for it too, and start it again after.
    tray_pid = os.environ.get("LOFT_TRAY_PID", "")
    by_tray = (home / TRAY).is_file() and (tray_pid.isdigit() or Path(sys.executable).name == TRAY)
    pids = [str(os.getpid())] + ([tray_pid] if tray_pid.isdigit() else [])
    if by_tray:
        start = f'start "" /D "{home}" "{home / TRAY}" --background'
    else:
        start = f'start "Loft" /D "{cwd}" "{home / PROGRAM}" {args}'
    script.write_text("\r\n".join([
        "@echo off",
        ":wait",
        # ping, not timeout: timeout quits at once without a console, as this script has none.
        *[f'tasklist /FI "PID eq {pid}" | find "{pid}" >nul && (ping -n 2 127.0.0.1 >nul & goto wait)' for pid in pids],
        f'rmdir /s /q "{previous}" 2>nul',
        f'move "{home}" "{previous}" >nul || goto start',
        f'move "{stage}" "{home}" >nul || move "{previous}" "{home}" >nul',
        f'if exist "{previous}\\config.toml" if not exist "{home}\\config.toml" copy /y "{previous}\\config.toml" "{home}\\" >nul',
        ":start",
        start,
        '(goto) 2>nul & del "%~f0"',
    ]) + "\r\n")
    env = {k: v for k, v in env.items() if k != "LOFT_TRAY_PID"}
    for flags in (DETACHED | BREAKAWAY, DETACHED):
        try:
            subprocess.Popen(["cmd", "/c", str(script)], env=env, creationflags=flags, close_fds=True,
                             cwd=str(home.parent))
            break
        except PermissionError:
            continue
    else:
        log.error("Couldn’t start the update script for Loft: Windows refused")
        return
    installed()
    _flush_logs()
    os._exit(UPDATING)


def _flush_logs() -> None:
    """os._exit skips Python's own clean-up, which would lose the last lines of server.log."""
    logging.shutdown()
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except Exception:
            pass


def tidy(cfg: Config) -> None:
    """When Loft starts: a download that was cut short isn't still "downloading", and what an
    installed update left beside Loft (the setup it ran, an old script) is cleared away."""
    if _load(cfg).get("downloading"):
        _save(cfg, downloading=False)
    home = install_dir()
    if not home:
        return
    current = parse(current_version())
    for left in home.parent.glob(f".{home.name}.update-*"):
        version = parse(left.name.split(".update-", 1)[-1])
        if version and current and version <= current:
            shutil.rmtree(left, ignore_errors=True)
    (home.parent / f".{home.name}.update.cmd").unlink(missing_ok=True)


# ---------- installing by itself ----------

def auto_install(cfg: Config, now: float | None = None) -> bool:
    """Install a downloaded update now, if this is a good moment: the admin allows it, nobody has
    used Loft for half an hour, and it's night (or the update has waited three days for one).
    Returns whether it started installing."""
    from .libsettings import get_library
    now = time.time() if now is None else now
    library = get_library(cfg)
    if not (library["check_updates"] and library["auto_install"]) or install_kind() == "git":
        return False
    if not status(cfg)["ready"] or quiet_for(now) < QUIET:
        return False
    state = _load(cfg)
    if now - (state.get("auto_tried_at") or 0) < RETRY:
        return False
    night = time.localtime(now).tm_hour in NIGHT
    if not night and now - (state.get("ready_at") or now) < PATIENCE:
        return False
    _save(cfg, auto_tried_at=now)
    try:
        version = install(cfg)
    except LookupError:
        return False
    log.warning("Nobody is reading, so Loft is installing %s by itself", version)
    return True


# ---------- the check, every few hours ----------

class UpdateChecker:
    """Checks a minute after starting, then every 6 hours, while the admin allows it; each hour it
    also sees whether a downloaded update can install itself."""

    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self._thread: threading.Thread | None = None
        self._wake = threading.Event()

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="loft-updates", daemon=True)
            self._thread.start()

    def trigger(self) -> None:
        self._wake.set()

    def _loop(self) -> None:
        try:
            tidy(self.cfg)
        except Exception:
            log.exception("Couldn’t tidy up after the last update")
        self._wake.wait(timeout=60)
        while True:
            self._wake.clear()
            try:
                from .libsettings import get_library
                due = time.time() - (_load(self.cfg).get("checked_at") or 0) > EVERY
                if get_library(self.cfg)["check_updates"] and due:
                    check(self.cfg)
                auto_install(self.cfg)
            except Exception:
                log.exception("Update check failed")
            self._wake.wait(timeout=3600)
