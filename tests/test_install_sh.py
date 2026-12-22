"""install.sh, the Linux server's one-command install, run against stand-ins for systemd, sudo and
GitHub (the real thing is tried on a fresh Ubuntu before a release)."""
import hashlib
import io
import os
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "install.sh"

pytestmark = pytest.mark.skipif(not shutil.which("bash") or not shutil.which("sha256sum"),
                                reason="needs bash and coreutils")

STUBS = {
    # No sudo here, so Loft gets a user service.
    "sudo": "exit 1",
    "systemctl": 'echo "systemctl $*" >> "$LOG"; exit 0',
    "loginctl": 'echo "loginctl $*" >> "$LOG"; exit 0',
    "ss": '[ -n "${BUSY:-}" ] && echo "LISTEN 0 4096 0.0.0.0:$BUSY 0.0.0.0:*"; exit 0',
    "hostname": "echo 192.168.1.20",
    # GitHub: the API answers with $TAG; downloads come from $WEB; the server's ping answers.
    "curl": r'''
out=""; url=""
while [ $# -gt 0 ]; do case "$1" in -o) out="$2"; shift 2;; -*) shift;; *) url="$1"; shift;; esac; done
case "$url" in
  *api.github.com*) echo "{\"tag_name\": \"$TAG\"}";;
  *127.0.0.1*/api/ping) echo '{"app":"loft","version":"x"}';;
  *) f="$WEB/${url##*/}"; [ -f "$f" ] || exit 22; cp "$f" "$out";;
esac
''',
}


def tarball(path: Path, program: bool = True) -> Path:
    with tarfile.open(path, "w:gz") as tar:
        def add(name: str, body: bytes, mode: int) -> None:
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(body), mode
            tar.addfile(info, io.BytesIO(body))
        if program:
            add("loft-server/loft-server", b"#!/bin/sh\necho loft\n", 0o755)
        add("loft-server/README.txt", b"Loft server\n", 0o644)
    return path


@pytest.fixture
def box(tmp_path):
    home, bin_, web = tmp_path / "home", tmp_path / "bin", tmp_path / "web"
    for d in (home, bin_, web):
        d.mkdir()
    for name, body in STUBS.items():
        (bin_ / name).write_text("#!/bin/sh\n" + body)
        (bin_ / name).chmod(0o755)
    env = {"HOME": str(home), "USER": "reader", "PATH": f"{bin_}:/usr/bin:/bin",
           "LOG": str(tmp_path / "calls.log"), "WEB": str(web), "TAG": "v9.9.9"}

    def run(*args: str, **extra: str) -> subprocess.CompletedProcess:
        return subprocess.run(["bash", str(SCRIPT), *args], env={**env, **extra}, capture_output=True,
                              text=True, timeout=120, stdin=subprocess.DEVNULL, start_new_session=True)
    run.home, run.web, run.tmp = home, web, tmp_path
    run.calls = lambda: (tmp_path / "calls.log").read_text() if (tmp_path / "calls.log").exists() else ""
    return run


def app(box) -> Path:
    return box.home / ".local/opt/loft/loft-server"


def unit(box) -> str:
    return (box.home / ".config/systemd/user/loft.service").read_text()


def test_it_installs_the_server_as_a_service_that_starts_with_the_computer(box):
    src = tarball(box.tmp / "loft-server-9.9.9-linux-x64.tar.gz")
    out = box(LOFT_SOURCE=str(src))
    assert out.returncode == 0, out.stderr
    assert (app(box) / "loft-server").stat().st_mode & 0o111
    text = unit(box)
    assert f"ExecStart={app(box)}/loft-server" in text
    assert f"WorkingDirectory={app(box)}" in text
    assert f"Environment=LOFT_DATA_DIR={box.home}/.local/share/loft" in text
    assert "Environment=LOFT_PORT=4545" in text
    assert "WantedBy=default.target" in text
    calls = box.calls()
    assert "systemctl --user enable loft.service" in calls
    assert "systemctl --user restart loft.service" in calls
    assert "loginctl enable-linger reader" in calls
    assert "Loft 9.9.9 is installed." in out.stdout
    assert "http://192.168.1.20:4545" in out.stdout
    assert (box.home / ".local/share/loft").is_dir()


def test_running_it_again_keeps_the_settings_and_the_port(box):
    src = tarball(box.tmp / "loft-server-9.9.9-linux-x64.tar.gz")
    assert box(LOFT_SOURCE=str(src), LOFT_PORT="4600").returncode == 0
    (app(box) / "config.toml").write_text("name = 'Our books'\n")
    (app(box).parent / ".loft-server.update-9.9.8").mkdir()   # an update that was under way
    out = box(LOFT_SOURCE=str(src))
    assert out.returncode == 0, out.stderr
    assert (app(box) / "config.toml").read_text() == "name = 'Our books'\n"
    assert "Environment=LOFT_PORT=4600" in unit(box)
    assert not (app(box).parent / ".loft-server.update-9.9.8").exists()
    assert "systemctl --user stop loft.service" in box.calls()


def test_it_downloads_the_latest_release_and_checks_it(box):
    name = "loft-server-9.9.9-linux-x64.tar.gz"
    src = tarball(box.web / name)
    (box.web / "SHA256SUMS.txt").write_text(f"{hashlib.sha256(src.read_bytes()).hexdigest()}  {name}\n")
    out = box()
    assert out.returncode == 0, out.stderr
    assert "Downloading Loft 9.9.9" in out.stdout
    assert (app(box) / "loft-server").exists()


def test_a_damaged_download_isnt_installed(box):
    name = "loft-server-9.9.9-linux-x64.tar.gz"
    tarball(box.web / name)
    (box.web / "SHA256SUMS.txt").write_text(f"{'0' * 64}  {name}\n")
    out = box()
    assert out.returncode != 0
    assert "checksum doesn't match" in out.stderr
    assert not app(box).exists()


def test_a_file_that_isnt_loft_isnt_installed(box):
    src = tarball(box.tmp / "loft-server-9.9.9-linux-x64.tar.gz", program=False)
    out = box(LOFT_SOURCE=str(src))
    assert out.returncode != 0
    assert "doesn't look like Loft" in out.stderr
    assert not app(box).exists()


def test_a_busy_port_is_named_before_anything_changes(box):
    src = tarball(box.tmp / "loft-server-9.9.9-linux-x64.tar.gz")
    out = box(LOFT_SOURCE=str(src), BUSY="4545")
    assert out.returncode != 0
    assert "already using port 4545" in out.stderr
    assert "LOFT_PORT=4546" in out.stderr
    assert not app(box).exists()


def test_uninstalling_removes_loft_and_keeps_the_library(box):
    src = tarball(box.tmp / "loft-server-9.9.9-linux-x64.tar.gz")
    assert box(LOFT_SOURCE=str(src)).returncode == 0
    (box.home / ".local/share/loft/loft.db").write_text("library")
    out = box("--uninstall")
    assert out.returncode == 0, out.stderr
    assert not app(box).exists()
    assert not (box.home / ".config/systemd/user/loft.service").exists()
    assert (box.home / ".local/share/loft/loft.db").read_text() == "library"
    assert "systemctl --user disable --now loft.service" in box.calls()


def test_it_says_so_when_github_cant_be_reached(box):
    out = box(TAG="")
    assert out.returncode != 0
    assert "Couldn't find Loft's latest release" in out.stderr
