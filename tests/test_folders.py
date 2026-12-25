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

    def refuse(self):
        raise PermissionError("no")
    monkeypatch.setattr(Path, "iterdir", refuse)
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
