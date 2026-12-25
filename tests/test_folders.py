"""The folder picker's listing: folder names only, for admins."""
from pathlib import Path

from fastapi.testclient import TestClient

from loft import folders


def test_folders_list_names_only(cfg, tmp_path):
    root = tmp_path / "pick"
    for name in ("banana", "Apple", ".hidden", "cherry"):
        (root / name).mkdir(parents=True)
    (root / "a-file.epub").write_bytes(b"x")
    got = folders.listing(cfg, str(root))
    assert got["path"] == str(root)
    assert got["parent"] == str(tmp_path)
    assert got["folders"] == [".hidden", "Apple", "banana", "cherry"]


def test_folders_empty_path_lists_home(cfg, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    assert folders.listing(cfg, "")["path"] == str(tmp_path)


def test_folders_root_has_no_parent(cfg):
    root = Path(Path.cwd().anchor)
    got = folders.listing(cfg, str(root))
    assert got["parent"] is None
    assert got["path"] == str(root)


def test_folders_bad_paths(client, tmp_path):
    (tmp_path / "a-file.txt").write_text("x")
    for bad in (str(tmp_path / "missing"), str(tmp_path / "a-file.txt"), "relative/path", "~"):
        r = client.get("/api/folders", params={"path": bad})
        assert r.status_code == 400, (bad, r.text)
        assert r.json()["detail"]


def test_folders_unreadable(cfg, tmp_path, monkeypatch):
    shut = tmp_path / "shut"
    shut.mkdir()

    def refuse(*a, **k):
        raise PermissionError("no")
    monkeypatch.setattr(folders.os, "scandir", refuse)
    try:
        folders.listing(cfg, str(shut))
    except ValueError as e:
        assert str(e) == "Loft can’t open this folder."
    else:
        raise AssertionError("expected ValueError")


def test_folders_odd_names(client, tmp_path):
    odd = tmp_path / "Who's #1? (2024) & co ü"
    (odd / "inner").mkdir(parents=True)
    got = client.get("/api/folders", params={"path": str(tmp_path)}).json()
    assert odd.name in got["folders"]
    inside = client.get("/api/folders", params={"path": str(odd)}).json()
    assert inside["folders"] == ["inner"]


def test_folders_places_include_home_and_books(cfg):
    got = folders.places(cfg)
    labels = [p["label"] for p in got]
    assert "Home" in labels
    assert str(cfg.books_dirs[0]) in [p["path"] for p in got]
    listing = folders.listing(cfg, str(cfg.books_dirs[0]))
    assert listing["places"] == got
    assert listing["books"] == [str(cfg.books_dirs[0])]


def test_folders_admins_only(client, app_lib):
    client.post("/api/users", json={"username": "sam", "password": "samsamsam"})
    sam = TestClient(app_lib.app)
    sam.post("/api/login", json={"username": "sam", "password": "samsamsam"})
    assert sam.get("/api/folders").status_code == 403
    assert client.get("/api/folders").status_code == 200


def test_folders_name_not_utf8_is_skipped(client, tmp_path):
    import os
    here = tmp_path / "odd"
    here.mkdir()
    os.mkdir(os.fsencode(str(here)) + b"/caf\xe9")
    (here / "plain").mkdir()
    r = client.get("/api/folders", params={"path": str(here)})
    assert r.status_code == 200, r.text
    assert r.json()["folders"] == ["plain"]


def test_folders_listing_does_not_stat_every_entry(cfg, tmp_path, monkeypatch):
    import os
    here = tmp_path / "big"
    for i in range(40):
        (here / f"d{i}").mkdir(parents=True)
        (here / f"f{i}.cbz").write_bytes(b"x")
    calls = []
    real = os.stat

    def counting(*a, **k):
        calls.append(a[0])
        return real(*a, **k)
    monkeypatch.setattr(os, "stat", counting)
    got = folders.listing(cfg, str(here))
    assert len(got["folders"]) == 40
    assert len(calls) < 20   # 80 entries; only the folder itself and the shortcuts are stat-ed


def test_folders_slow_listing_gives_up(client, monkeypatch):
    import time
    monkeypatch.setattr(folders, "TIMEOUT", 0.2)
    monkeypatch.setattr(folders, "listing", lambda cfg, path="": time.sleep(2))
    started = time.monotonic()
    r = client.get("/api/folders", params={"path": "/"})
    assert r.status_code == 400
    assert r.json()["detail"] == "Loft can’t open this folder."
    assert time.monotonic() - started < 1.5


def test_folders_windows_drives_are_not_probed(monkeypatch):
    import os
    monkeypatch.setattr(os, "listdrives", lambda: ["C:\\", "Z:\\"], raising=False)

    def probe(p):
        raise AssertionError(f"probed {p}")
    monkeypatch.setattr(os.path, "isdir", probe)
    assert folders._drives(windows=True) == [{"label": "C:", "path": "C:\\"}, {"label": "Z:", "path": "Z:\\"}]


def test_folders_unreadable_home_falls_back_to_books(cfg, tmp_path, monkeypatch):
    monkeypatch.setattr(folders, "_home", lambda: tmp_path / "no-such-home")
    assert folders.listing(cfg, "")["path"] == str(cfg.books_dirs[0])
