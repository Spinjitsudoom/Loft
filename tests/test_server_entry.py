"""packaging/server_entry.py: on Windows, loft-server.exe started by hand hands over to the tray."""

import importlib.util
from pathlib import Path

import pytest

ENTRY = Path(__file__).resolve().parent.parent / "packaging" / "server_entry.py"


@pytest.fixture
def entry():
    spec = importlib.util.spec_from_file_location("loft_server_entry", ENTRY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("platform, env, argv, consoles, hand_over", [
    ("win32", {}, ["loft-server.exe"], 1, True),                         # double-clicked, or an old shortcut
    ("win32", {"LOFT_TRAY_PID": "42"}, ["loft-server.exe"], 1, False),   # the tray started it, hidden
    ("win32", {}, ["loft-server.exe"], 2, False),                        # typed in a terminal
    ("win32", {}, ["loft-server.exe", "--help"], 1, False),              # asked for something
    ("linux", {}, ["loft-server"], 1, False),
])
def test_who_hands_over_to_the_tray(entry, platform, env, argv, consoles, hand_over):
    assert entry.started_by_hand(platform, env, argv, consoles) is hand_over


def test_the_cover_text_worker_flag(entry):
    assert entry.worker_args(["loft-server", "--cover-text-worker", "/data/addons/covertext-1"]) == ["/data/addons/covertext-1"]
    assert entry.worker_args(["loft-server", "--cover-text-worker"]) == [""]
    assert entry.worker_args(["loft-server"]) is None
    assert entry.worker_args(["loft-server", "--help"]) is None


def test_the_worker_flag_runs_the_worker_not_the_server(entry, monkeypatch):
    from loft import covertext_worker
    ran = []
    monkeypatch.setattr(covertext_worker, "main", lambda argv: ran.append(argv) or 0)
    monkeypatch.setattr(entry, "main", lambda: pytest.fail("the server mustn't start"))
    with pytest.raises(SystemExit) as stopped:
        entry.start(["loft-server", "--cover-text-worker", "/p"])
    assert ran == [["/p"]] and stopped.value.code == 0
