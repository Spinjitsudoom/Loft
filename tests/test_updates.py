"""Updating Loft: finding a newer release, downloading the standalone server, and swapping it in."""

import hashlib
import io
import json
import os
import stat
import tarfile
import time
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from loft import auth, libsettings, updates
from loft.app import create_app
from loft.db import session


def server_tar(version: str) -> bytes:
    """A stand-in release archive for Linux: one folder holding the program."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, text, mode in [("loft-server", f"#!/bin/sh\necho {version}\n", 0o755), ("README.txt", "hi", 0o644)]:
            data = text.encode()
            info = tarfile.TarInfo(f"loft-server-{version}-linux-x64/{name}")
            info.size, info.mode = len(data), mode
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


@pytest.fixture
def release(monkeypatch, tmp_path):
    """GitHub, faked: a release whose files are served from memory. Returns the files to change."""
    monkeypatch.setattr(updates, "current_version", lambda: "0.1.1")
    monkeypatch.setattr(updates, "system", lambda: ("linux", "x64"))
    monkeypatch.setattr(updates.sys, "platform", "linux")
    home = tmp_path / "opt" / "loft-server"
    home.mkdir(parents=True)
    (home / "loft-server").write_text("old")
    (home / "config.toml").write_text("port = 4545\n")
    monkeypatch.setenv("LOFT_UPDATES_INSTALL", str(home))
    archive = server_tar("0.1.2")
    files = {
        "loft-server-0.1.2-linux-x64.tar.gz": archive,
        "SHA256SUMS.txt": f"{hashlib.sha256(archive).hexdigest()}  loft-server-0.1.2-linux-x64.tar.gz\n".encode(),
    }
    meta = {"tag_name": "v0.1.2", "html_url": "https://github.com/Spinjitsudoom/Loft/releases/tag/v0.1.2",
            "draft": False, "prerelease": False}

    def fake_get(url, limit):
        if url == updates.LATEST:
            assets = [{"name": n, "browser_download_url": f"https://github.com/dl/{n}"} for n in files]
            return json.dumps({**meta, "assets": assets}).encode()
        return files[url.rsplit("/", 1)[1]]

    def fake_download(url, to):
        to.write_bytes(files[url.rsplit("/", 1)[1]])

    monkeypatch.setattr(updates, "_get", fake_get)
    monkeypatch.setattr(updates, "_download", fake_download)
    return {"files": files, "meta": meta, "home": home}


def admin_notes(cfg):
    with session(cfg.db_path) as con:
        return [r["text"] for r in con.execute("SELECT text FROM notifications WHERE kind = 'update' ORDER BY id")]


def test_versions():
    assert updates.parse("v0.1.2")[:3] == (0, 1, 2) and updates.parse("0.10.0")[:3] == (0, 10, 0)
    assert updates.parse("0.2.0-beta") is None and updates.parse("") is None
    assert updates.newer("0.1.10", "0.1.9") and not updates.newer("0.1.1", "0.1.1")
    assert not updates.newer("nonsense", "0.1.1")


@pytest.mark.parametrize("plat, machine, name", [
    ("linux", "x86_64", "loft-server-0.1.2-linux-x64.tar.gz"),
    ("darwin", "arm64", "loft-server-0.1.2-macos-arm64.zip"),
    ("win32", "AMD64", "loft-server-0.1.2-windows-x64.zip"),
])
def test_asset_names_match_the_build(monkeypatch, plat, machine, name):
    monkeypatch.setattr(updates.sys, "platform", plat)
    monkeypatch.setattr(updates.platform, "machine", lambda: machine)
    assert updates.asset_name("0.1.2") == name


def test_a_newer_release_is_downloaded_and_admins_are_told(cfg, release):
    auth.create_user(cfg, "ann", "correct horse battery", admin=True)
    now = updates.check(cfg)
    assert now["newer"] and now["latest"] == "0.1.2" and now["ready"] and not now["error"]
    stage = updates.staging_dir("0.1.2")
    assert (stage / "loft-server").read_text().strip().endswith("0.1.2")
    assert os.stat(stage / "loft-server").st_mode & stat.S_IXUSR
    assert (release["home"] / "loft-server").read_text() == "old"   # nothing changes until asked
    assert admin_notes(cfg) == ["Loft 0.1.2 is ready: it installs itself tonight, or restart to update in Library settings"]
    updates.check(cfg)
    assert len(admin_notes(cfg)) == 1   # told once


def test_a_bad_checksum_is_never_installed(cfg, release):
    release["files"]["SHA256SUMS.txt"] = b"0" * 64 + b"  loft-server-0.1.2-linux-x64.tar.gz\n"
    now = updates.check(cfg)
    assert now["newer"] and not now["ready"] and "couldn’t be downloaded" in now["error"]
    assert not updates.staging_dir("0.1.2").exists()


def test_same_version_or_drafts_change_nothing(cfg, release):
    release["meta"]["tag_name"] = "v0.1.1"
    assert not updates.check(cfg)["newer"]
    release["meta"].update(tag_name="v0.9.0", prerelease=True)
    assert not updates.check(cfg)["newer"]
    assert admin_notes(cfg) == []


def test_other_installs_are_only_told(cfg, release, monkeypatch):
    monkeypatch.delenv("LOFT_UPDATES_INSTALL")
    auth.create_user(cfg, "ann", "correct horse battery", admin=True)
    now = updates.check(cfg)
    assert now["newer"] and not now["can_install"] and not now["ready"]
    assert admin_notes(cfg) == ["Loft 0.1.2 is out"]


def test_github_unreachable(cfg, release, monkeypatch):
    def down(url, limit):
        raise OSError("no network")
    monkeypatch.setattr(updates, "_get", down)
    now = updates.check(cfg)
    assert not now["newer"] and "couldn’t reach GitHub" in now["error"]


def test_restarting_swaps_the_folders_and_keeps_config(cfg, release, monkeypatch):
    updates.check(cfg)
    started = []
    monkeypatch.setattr(updates.os, "execve", lambda path, argv, env: started.append((path, env)))
    home = release["home"]
    updates._restart_into("0.1.2")
    assert (home / "loft-server").read_text().strip().endswith("0.1.2")
    assert (home / "config.toml").read_text() == "port = 4545\n"
    assert (home.with_name("loft-server.previous") / "loft-server").read_text() == "old"
    assert not updates.staging_dir("0.1.2").exists()
    assert started[0][0] == str(home / "loft-server")
    assert started[0][1]["PYINSTALLER_RESET_ENVIRONMENT"] == "1"


@pytest.fixture
def windows_setup_install(release, monkeypatch):
    """The release above, seen from a copy installed on Windows by the setup."""
    monkeypatch.setattr(updates.sys, "platform", "win32")
    monkeypatch.setattr(updates, "system", lambda: ("windows", "x64"))
    monkeypatch.setattr(updates, "PROGRAM", "loft-server.exe")
    home = release["home"]
    (home / "loft-server.exe").write_text("old")
    (home / "unins000.exe").write_bytes(b"MZ uninstaller")
    setup = b"MZ setup for 0.1.2"
    name = "loft-server-0.1.2-windows-x64-setup.exe"
    release["files"].clear()
    release["files"].update({
        name: setup,
        "loft-server-0.1.2-windows-x64.zip": b"not this one",
        "SHA256SUMS.txt": f"{hashlib.sha256(setup).hexdigest()}  {name}\n".encode(),
    })
    return {**release, "name": name, "setup": setup}


def test_copies_installed_by_the_setup_download_the_next_setup(cfg, windows_setup_install):
    assert updates.asset_name("0.1.2") == windows_setup_install["name"]
    now = updates.check(cfg)
    assert now["ready"] and not now["error"]
    assert (updates.staging_dir("0.1.2") / windows_setup_install["name"]).read_bytes() == windows_setup_install["setup"]


def test_a_setup_with_a_bad_checksum_is_never_run(cfg, windows_setup_install):
    windows_setup_install["files"][windows_setup_install["name"]] = b"MZ something else"
    now = updates.check(cfg)
    assert not now["ready"] and "couldn’t be downloaded" in now["error"]


def restart_script(monkeypatch, version) -> str:
    started = []
    monkeypatch.setattr(updates.subprocess, "Popen", lambda args, **kw: started.append(args))
    monkeypatch.setattr(updates.os, "_exit", lambda code: started.append(("exit", code)))
    updates._restart_into(version)
    assert started[-1] == ("exit", updates.UPDATING)
    script = Path(started[0][-1])
    return script.read_text()


def start_setup(monkeypatch, version, refuse_breakaway=False) -> list:
    """Restart into `version` on a setup install; returns each Popen call as (args, kwargs)."""
    calls = []
    def popen(args, **kw):
        calls.append((args, kw))
        if refuse_breakaway and kw.get("creationflags", 0) & updates.BREAKAWAY:
            raise PermissionError(5, "Access is denied")
    monkeypatch.setattr(updates.subprocess, "Popen", popen)
    monkeypatch.setattr(updates.os, "_exit", lambda code: calls.append(("exit", code)))
    updates._restart_into(version)
    return calls


def test_restarting_a_setup_install_starts_the_setup_and_lets_it_do_the_rest(cfg, windows_setup_install, monkeypatch, tmp_path):
    # Like Shelf: the setup itself closes Loft, installs over it and starts it again. No script is
    # left running after Loft, and Loft keeps answering until the setup closes it.
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("LOFT_TRAY_PID", "4242")
    updates.check(cfg)
    home, stage = windows_setup_install["home"], updates.staging_dir("0.1.2")
    calls = start_setup(monkeypatch, "0.1.2")
    assert len(calls) == 1                                  # one start, and no exit
    args, kw = calls[0]
    log = tmp_path / "local" / "Loft" / "update-setup.log"
    assert args == [str(stage / windows_setup_install["name"]), "/VERYSILENT", "/SUPPRESSMSGBOXES",
                    "/NORESTART", "/SP-", f"/LOG={log}"]
    assert kw["creationflags"] & updates.BREAKAWAY          # outlives Loft whatever started Loft
    assert kw["env"]["PYINSTALLER_RESET_ENVIRONMENT"] == "1" and "LOFT_TRAY_PID" not in kw["env"]
    assert log.parent.is_dir()
    assert not list(home.parent.glob("*.cmd"))
    assert (home / "loft-server.exe").read_text() == "old"  # the setup does the replacing


def test_when_windows_wont_let_the_setup_break_away_it_still_starts(cfg, windows_setup_install, monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    updates.check(cfg)
    calls = start_setup(monkeypatch, "0.1.2", refuse_breakaway=True)
    assert [bool(kw["creationflags"] & updates.BREAKAWAY) for _, kw in calls] == [True, False]
    assert ("exit", updates.UPDATING) not in calls


def test_a_setup_that_cant_start_leaves_loft_running(cfg, windows_setup_install, monkeypatch, tmp_path, caplog):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    updates.check(cfg)
    def popen(args, **kw):
        raise OSError(2, "The system cannot find the file specified")
    monkeypatch.setattr(updates.subprocess, "Popen", popen)
    monkeypatch.setattr(updates.os, "_exit", lambda code: pytest.fail("Loft stopped"))
    updates._restart_into("0.1.2")
    assert "Couldn’t start the setup for Loft 0.1.2" in caplog.text


def test_restarting_an_unpacked_windows_copy_still_swaps_folders(cfg, release, monkeypatch):
    monkeypatch.setattr(updates.sys, "platform", "win32")
    updates.check(cfg)
    script = restart_script(monkeypatch, "0.1.2")
    assert "/VERYSILENT" not in script and f'move "{updates.staging_dir("0.1.2")}"' in script


def test_an_unpacked_copy_run_by_the_tray_comes_back_with_the_tray(cfg, release, monkeypatch):
    monkeypatch.setattr(updates.sys, "platform", "win32")
    (release["home"] / "Loft Server.exe").write_text("tray")
    monkeypatch.setenv("LOFT_TRAY_PID", "4242")
    updates.check(cfg)
    script = restart_script(monkeypatch, "0.1.2")
    assert f'move "{updates.staging_dir("0.1.2")}"' in script
    assert f'"{release["home"] / "Loft Server.exe"}" --background' in script


def test_the_folder_swap_script_waits_without_a_console(cfg, release, monkeypatch):
    # "timeout" quits at once when there's no console (as for a script Loft starts in the
    # background), so waiting for Loft to stop used it to spin; ping waits anywhere.
    monkeypatch.setattr(updates.sys, "platform", "win32")
    updates.check(cfg)
    script = restart_script(monkeypatch, "0.1.2")
    assert "timeout" not in script and "ping -n 2 127.0.0.1 >nul" in script


def test_leftovers_of_an_installed_update_are_cleared(cfg, windows_setup_install):
    home = windows_setup_install["home"]
    done = home.parent / f".{home.name}.update-0.1.1"      # the version running now: installed
    done.mkdir()
    (done / "loft-server-0.1.1-windows-x64-setup.exe").write_bytes(b"MZ")
    waiting = updates.staging_dir("0.1.2")                  # newer: still to be installed
    waiting.mkdir()
    script = home.parent / f".{home.name}.update.cmd"
    script.write_text("@echo off")
    updates.tidy(cfg)
    assert not done.exists() and not script.exists() and waiting.is_dir()


def test_a_download_cut_short_doesnt_say_downloading_forever(cfg, release):
    updates.check(cfg, download=False)
    updates._save(cfg, downloading=True)                    # Loft stopped in the middle of it
    assert updates.status(cfg)["downloading"]
    updates.tidy(cfg)
    assert not updates.status(cfg)["downloading"]


def zip_with(entries) -> Path:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data, mode in entries:
            info = zipfile.ZipInfo(name)
            info.external_attr = mode << 16
            z.writestr(info, data)
    return buf


def test_zips_keep_links_and_execute_bits(tmp_path):
    archive = tmp_path / "a.zip"
    archive.write_bytes(zip_with([
        ("s/loft-server", "x", stat.S_IFREG | 0o755),
        ("s/_internal/lib.dylib", "lib", stat.S_IFREG | 0o644),
        ("s/_internal/Python", "lib.dylib", stat.S_IFLNK | 0o777),
    ]).getvalue())
    updates.unpack(archive, tmp_path / "out")
    assert os.stat(tmp_path / "out/s/loft-server").st_mode & stat.S_IXUSR
    assert os.readlink(tmp_path / "out/s/_internal/Python") == "lib.dylib"


@pytest.mark.parametrize("entry", [
    ("../evil", "x", stat.S_IFREG | 0o644),
    ("s/link", "../../etc/passwd", stat.S_IFLNK | 0o777),
    ("s/abs", "/etc/passwd", stat.S_IFLNK | 0o777),
])
def test_zips_cant_write_outside(tmp_path, entry):
    archive = tmp_path / "a.zip"
    archive.write_bytes(zip_with([entry]).getvalue())
    with pytest.raises(ValueError):
        updates.unpack(archive, tmp_path / "out")


def test_routes_are_for_admins(cfg, release):
    app = create_app(cfg, scan_on_start=False)
    client = TestClient(app)
    admin = auth.create_user(cfg, "ann", "correct horse battery", admin=True)
    member = auth.create_user(cfg, "bob", "correct horse battery")
    as_member = {"Authorization": f"Bearer {auth.make_token(cfg, member)}"}
    as_admin = {"Authorization": f"Bearer {auth.make_token(cfg, admin)}"}
    assert client.get("/api/updates").status_code == 401
    for method, path in [("get", "/api/updates"), ("post", "/api/updates/check"), ("post", "/api/updates/install")]:
        assert getattr(client, method)(path, headers=as_member).status_code == 403
    assert client.post("/api/updates/install", headers=as_admin).status_code == 409
    assert client.get("/api/updates", headers=as_admin).json()["current"] == "0.1.1"


def test_the_switch(cfg):
    assert libsettings.get_library(cfg)["check_updates"] is True
    assert libsettings.update_library(cfg, {"check_updates": False})["check_updates"] is False


def test_check_now_without_downloading_waits_to_tell(cfg, release):
    auth.create_user(cfg, "ann", "correct horse battery", admin=True)
    assert updates.check(cfg, download=False)["newer"]
    assert admin_notes(cfg) == []
    updates.check(cfg)
    assert admin_notes(cfg) == ["Loft 0.1.2 is ready: it installs itself tonight, or restart to update in Library settings"]


def test_every_part_has_the_same_version():
    """The server, desktop app and Android app are released together, so they share one number."""
    import re
    import tomllib
    root = Path(__file__).resolve().parent.parent
    server = tomllib.loads((root / "pyproject.toml").read_text())["project"]["version"]
    desktop = json.loads((root / "desktop" / "package.json").read_text())["version"]
    android = re.search(r'VERSION_NAME:-([0-9.]+)\}', (root / "android-lite" / "build.sh").read_text())[1]
    # A test build is spelt 0.2.2rc1 for Python and 0.2.2-rc1 for npm: the same version either way.
    # (Loft Lite's local default carries only the number; a release passes the whole version.)
    assert updates.parse(server) == updates.parse(desktop)
    assert updates.parse(server)[:3] == updates.parse(android)[:3]


NOTES = [
    {"version": "0.1.3", "date": "2026-11-21", "new": [{"title": "Later", "text": "Not out yet."}], "fixed": []},
    {"version": "0.1.2", "date": "2026-11-20", "new": [{"title": "Shelves", "text": "Put books on shelves.", "admin": True}],
     "fixed": ["Covers load faster.", {"text": "The Windows server starts in the tray.", "admin": True}]},
    {"version": "0.1.1", "date": "2026-11-19", "new": [], "fixed": ["This version."]},
]


def test_the_next_versions_notes_come_with_the_check(cfg, release):
    release["files"]["whatsnew.json"] = json.dumps(NOTES).encode()
    now = updates.check(cfg, download=False)
    assert now["notes"] == [NOTES[1]]   # newer than this one, up to the release that's out


@pytest.mark.parametrize("body", [b"not json", b'{"version": "0.1.2"}', json.dumps([{"version": "0.1.2", "new": "x"}]).encode(),
                                  json.dumps([{"version": "0.1.2", "fixed": [{"admin": True}]}]).encode()])
def test_notes_that_dont_make_sense_are_left_out(cfg, release, body):
    release["files"]["whatsnew.json"] = body
    now = updates.check(cfg, download=False)
    assert now["newer"] and now["notes"] == []


def test_a_release_without_notes_still_updates(cfg, release):
    now = updates.check(cfg)
    assert now["ready"] and now["notes"] == []


# ---------- the quiet clock: when nobody is using Loft ----------

def test_background_polls_dont_count_as_use():
    updates.used("GET", "/api/books", now=1000.0)
    for path in ("/api/notifications", "/api/ping", "/api/status", "/api/updates"):
        updates.used("GET", path, now=5000.0)
    assert updates.quiet_for(now=5000.0) == 4000.0


def test_anything_else_counts_as_use():
    updates.used("PUT", "/api/books/3/progress", now=2000.0)
    assert updates.quiet_for(now=2010.0) == 10.0
    updates.used("POST", "/api/updates/check", now=2020.0)  # a poll path, but not a GET
    assert updates.quiet_for(now=2020.0) == 0.0


def test_requests_reach_the_quiet_clock(client):
    updates.used("GET", "/x", now=0.0)
    client.get("/api/notifications")
    assert updates.quiet_for() > 1000
    client.get("/api/library")
    assert updates.quiet_for() < 60


# ---------- installing by itself, on a quiet night ----------

def at(hour: int) -> float:
    return time.mktime((2026, 12, 22, hour, 0, 0, 0, 0, -1))


@pytest.fixture
def installs(monkeypatch):
    calls = []
    monkeypatch.setattr(updates, "install", lambda cfg, by=None: calls.append(by) or "0.1.2")
    return calls


@pytest.fixture
def quiet(monkeypatch):
    def set_(seconds):
        monkeypatch.setattr(updates, "quiet_for", lambda now=None: seconds)
    return set_


def ready_tonight(cfg):
    updates.check(cfg)
    updates._save(cfg, ready_at=at(0))   # so the real date the tests run on can't matter


def test_test_builds_come_before_their_release():
    assert updates.newer("0.2.1", "0.2.1-test2") and updates.newer("0.2.1-test2", "0.2.1-test1")
    assert updates.newer("0.2.1-test1", "0.2.0") and not updates.newer("0.2.1-test1", "0.2.1")
    assert updates.parse("0.2.1rc1") < updates.parse("0.2.1")


def test_six_hours_between_checks():
    assert updates.EVERY == 6 * 3600


def test_it_installs_on_a_quiet_night(cfg, release, installs, quiet):
    ready_tonight(cfg)
    quiet(31 * 60)
    assert updates.auto_install(cfg, now=at(3)) is True
    assert installs == [None]


def test_not_during_the_day_or_while_someone_reads(cfg, release, installs, quiet):
    ready_tonight(cfg)
    quiet(31 * 60)
    assert updates.auto_install(cfg, now=at(14)) is False
    quiet(10 * 60)
    assert updates.auto_install(cfg, now=at(3)) is False
    assert installs == []


def test_after_three_days_any_quiet_moment_will_do(cfg, release, installs, quiet):
    updates.check(cfg)
    updates._save(cfg, ready_at=at(14) - 3 * 86400 - 1)
    quiet(31 * 60)
    assert updates.auto_install(cfg, now=at(14)) is True


def test_a_failed_unattended_install_waits_20_hours(cfg, release, installs, quiet):
    ready_tonight(cfg)
    quiet(31 * 60)
    assert updates.auto_install(cfg, now=at(3)) is True
    assert updates.auto_install(cfg, now=at(4)) is False                  # still on the old version
    assert updates.auto_install(cfg, now=at(3) + 20 * 3600 + 1) is False  # 23:00: not night
    assert updates.auto_install(cfg, now=at(3) + 24 * 3600) is True
    assert installs == [None, None]


def test_nothing_installs_when_checking_is_off(cfg, release, installs, quiet):
    ready_tonight(cfg)
    quiet(31 * 60)
    libsettings.update_library(cfg, {"check_updates": False})
    assert updates.auto_install(cfg, now=at(3)) is False


def test_nothing_installs_when_the_switch_is_off(cfg, release, installs, quiet):
    ready_tonight(cfg)
    quiet(31 * 60)
    libsettings.update_library(cfg, {"auto_install": False})
    assert updates.auto_install(cfg, now=at(3)) is False


def test_nothing_to_install_means_nothing_happens(cfg, release, installs, quiet):
    quiet(31 * 60)
    assert updates.auto_install(cfg, now=at(3)) is False


def test_the_auto_install_switch(cfg):
    assert libsettings.get_library(cfg)["auto_install"] is True
    assert libsettings.update_library(cfg, {"auto_install": False})["auto_install"] is False
    with pytest.raises(ValueError):
        libsettings.update_library(cfg, {"auto_install": "yes"})


def test_with_the_switch_off_admins_are_asked_to_restart(cfg, release):
    auth.create_user(cfg, "ann", "correct horse battery", admin=True)
    libsettings.update_library(cfg, {"auto_install": False})
    updates.check(cfg)
    assert admin_notes(cfg) == ["Loft 0.1.2 is ready to install: restart to update in Library settings"]


def test_an_unattended_install_is_logged_as_by_itself(cfg, release, monkeypatch):
    updates.check(cfg)
    done = []
    monkeypatch.setattr(updates, "_restart_into", lambda version, installed: (installed(), done.append(version)))
    monkeypatch.setattr(updates.threading, "Timer", lambda delay, fn, args: type("T", (), {"start": lambda self: fn(*args)})())
    updates.install(cfg)
    assert done == ["0.1.2"]
    with session(cfg.db_path) as con:
        texts = [r["text"] for r in con.execute("SELECT text FROM activity WHERE kind = 'loft.update_installed'")]
    assert texts == ["installed Loft 0.1.2 by itself"]


def test_leftovers_of_a_test_build_update_are_cleared(cfg, windows_setup_install):
    home = windows_setup_install["home"]
    done = home.parent / f".{home.name}.update-0.0.9-test1"
    done.mkdir()
    updates.tidy(cfg)
    assert not done.exists()


# ---------- a source copy (a git checkout) updates with git, when asked ----------

class GitCopy:
    def __init__(self):
        self.calls, self.downloads = [], []
        self.status, self.pull_code, self.sync_code, self.restarted = "", 0, 0, False
        self.heads = ["aaa\n", "bbb\n"]   # HEAD before and after pulling
        self.sync_timeout = False


@pytest.fixture
def git_copy(release, monkeypatch, tmp_path):
    import subprocess as sp
    copy = GitCopy()
    source = tmp_path / "source"
    (source / ".git").mkdir(parents=True)
    monkeypatch.setattr(updates, "SOURCE", source)
    monkeypatch.delenv("LOFT_UPDATES_INSTALL", raising=False)
    monkeypatch.setattr(updates.shutil, "which", lambda name: f"/usr/bin/{name}")
    copy.uv = "/usr/bin/uv"

    def run(args, **kw):
        copy.calls.append(list(args))
        if args[3:4] == ["status"]:
            return sp.CompletedProcess(args, 0, copy.status, "")
        if args[3:4] == ["rev-parse"]:
            return sp.CompletedProcess(args, 0, copy.heads.pop(0) if len(copy.heads) > 1 else copy.heads[0], "")
        if args[3:4] == ["pull"]:
            return sp.CompletedProcess(args, copy.pull_code, "", "not possible to fast-forward" if copy.pull_code else "")
        if args[1:2] == ["sync"]:
            if copy.sync_timeout:
                raise sp.TimeoutExpired(args, 600)
            return sp.CompletedProcess(args, copy.sync_code, "", "no wheel for that" if copy.sync_code else "")
        return sp.CompletedProcess(args, 0, "", "")
    monkeypatch.setattr(updates.subprocess, "run", run)
    monkeypatch.setattr(updates, "_download", lambda url, to: copy.downloads.append(url))
    monkeypatch.setattr(updates, "_restart_in_place", lambda: setattr(copy, "restarted", True))
    return copy


def test_a_source_copy_is_told_and_offered_update(cfg, release, git_copy):
    updates.check(cfg)
    s = updates.status(cfg)
    assert s["how"] == "git" and s["ready"] is True and s["can_install"] is True
    assert git_copy.downloads == []   # nothing is downloaded: git brings the code


def test_update_pulls_syncs_and_restarts(cfg, release, git_copy):
    updates.check(cfg)
    updates._update_git("0.1.2")
    steps = [c[3] if c[0] == "git" else c[1] for c in git_copy.calls]
    assert steps == ["status", "rev-parse", "pull", "rev-parse", "sync"]
    assert all(c[:3] == ["git", "-C", str(updates.SOURCE)] for c in git_copy.calls if c[0] == "git")
    assert git_copy.calls[2][3:] == ["pull", "--ff-only"]
    assert git_copy.restarted


def test_a_changed_copy_isnt_pulled(cfg, release, git_copy):
    git_copy.status = " M src/loft/app.py\n"
    with pytest.raises(ValueError, match="This copy has changes of its own"):
        updates._update_git("0.1.2")
    assert len(git_copy.calls) == 1 and not git_copy.restarted


def test_a_failed_pull_doesnt_restart(cfg, release, git_copy):
    git_copy.pull_code = 1
    with pytest.raises(ValueError, match="git pull failed"):
        updates._update_git("0.1.2")
    assert not git_copy.restarted


def test_a_source_copy_never_installs_by_itself(cfg, release, git_copy, quiet, monkeypatch):
    updates.check(cfg)
    updates._save(cfg, ready_at=0)
    quiet(31 * 60)
    monkeypatch.setattr(updates, "_update_git", lambda *a, **k: pytest.fail("pulled by itself"))
    assert updates.auto_install(cfg, now=at(3)) is False


def test_update_route_reports_a_changed_copy(cfg, release, git_copy):
    admin = auth.create_user(cfg, "ann", "correct horse battery", admin=True)
    client = TestClient(create_app(cfg, scan_on_start=False))
    updates.check(cfg)
    git_copy.status = " M src/loft/app.py\n"
    r = client.post("/api/updates/install", headers={"Authorization": f"Bearer {auth.make_token(cfg, admin)}"})
    assert r.status_code == 409 and "changes of its own" in r.json()["detail"]
    assert not git_copy.restarted


def test_a_source_copy_asks_the_admin_to_update(cfg, release, git_copy):
    auth.create_user(cfg, "ann", "correct horse battery", admin=True)
    updates.check(cfg)
    assert admin_notes(cfg) == ["Loft 0.1.2 is out: update this copy in Library settings"]


def rolled_back(copy):
    return any(c[3:] == ["reset", "--keep", "aaa"] for c in copy.calls if c[0] == "git")


def test_a_failed_sync_puts_the_old_code_back_and_doesnt_restart(cfg, release, git_copy):
    git_copy.sync_code = 1
    with pytest.raises(ValueError, match="Python packages"):
        updates._update_git("0.1.2")
    assert rolled_back(git_copy) and not git_copy.restarted


def test_a_sync_that_takes_too_long_puts_the_old_code_back(cfg, release, git_copy):
    git_copy.sync_timeout = True
    with pytest.raises(ValueError, match="Python packages"):
        updates._update_git("0.1.2")
    assert rolled_back(git_copy) and not git_copy.restarted


def test_without_uv_the_old_code_stays(cfg, release, git_copy, monkeypatch):
    monkeypatch.setattr(updates.shutil, "which", lambda name: None if name == "uv" else f"/usr/bin/{name}")
    with pytest.raises(ValueError, match="uv"):
        updates._update_git("0.1.2")
    assert rolled_back(git_copy) and not git_copy.restarted


def test_a_pull_that_brings_nothing_says_so(cfg, release, git_copy):
    git_copy.heads = ["aaa\n", "aaa\n"]
    with pytest.raises(ValueError, match="doesn’t have Loft 0.1.2 yet"):
        updates._update_git("0.1.2")
    assert not git_copy.restarted


def test_an_open_book_page_isnt_use():
    updates.used("GET", "/api/books", now=1000.0)
    updates.used("GET", "/api/books/12/discussion", now=5000.0)   # polled every 10 s while a book page is open
    assert updates.quiet_for(now=5000.0) == 4000.0
    updates.used("POST", "/api/books/12/discussion", now=6000.0)  # writing a comment is use
    assert updates.quiet_for(now=6000.0) == 0.0


def test_update_check_ignores_the_cover_text_pack_release(cfg, release):
    release["meta"]["tag_name"] = "covertext-1"
    assert not updates.check(cfg)["newer"]
