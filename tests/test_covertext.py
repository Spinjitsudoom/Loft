"""The cover-text add-on: downloading the pack, and reading covers in a separate process."""
import re
import hashlib
import io
import sys
import textwrap
import time
import zipfile

import pytest

from loft import covertext, libsettings


def _zip(files: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


STUB = textwrap.dedent('''
    class _Result:
        def __init__(self):
            self.txts = ("VALIANT", "28th MARCH, 1964")
            self.scores = (0.98, 0.91)
            self.boxes = [[[60, 40], [540, 40], [540, 200], [60, 200]], [[300, 800], [580, 800], [580, 840], [300, 840]]]

    class RapidOCR:
        def __call__(self, image):
            assert isinstance(image, bytes)
            return _Result()
''')


@pytest.fixture
def pack(cfg, monkeypatch):
    """A fake pack for this system holding a stub engine; its checksum is the one Loft expects."""
    data = _zip({"rapidocr/__init__.py": STUB})
    monkeypatch.setattr(covertext, "platform_key", lambda *a: "linux-x64")
    monkeypatch.setattr(covertext, "PACK_SHA256", {"linux-x64": hashlib.sha256(data).hexdigest()})
    monkeypatch.setattr(covertext, "_frozen", lambda: False)
    monkeypatch.setattr(covertext, "_python_fits", lambda: True)
    sent = {"data": data}

    def download(url, to, progress):
        to.write_bytes(sent["data"])
        progress(len(sent["data"]), len(sent["data"]))
    monkeypatch.setattr(covertext, "_download", download)
    covertext._reset()
    yield sent
    covertext.stop()
    covertext._reset()


def _cover() -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (600, 900), "white").save(buf, "JPEG")
    return buf.getvalue()


# ---------- which pack ----------

@pytest.mark.parametrize("system,machine,key", [
    ("win32", "AMD64", "windows-x64"), ("darwin", "arm64", "macos-arm64"),
    ("linux", "x86_64", "linux-x64"), ("linux", "aarch64", "linux-arm64"), ("freebsd14", "amd64", None),
    ("darwin", "x86_64", None)])
def test_platform_keys(system, machine, key):
    assert covertext.platform_key(system, machine) == key


def test_pack_address():
    assert covertext.pack_url("linux-x64") == \
        "https://github.com/Spinjitsudoom/Loft/releases/download/covertext-1/loft-covertext-1-linux-x64.zip"


# ---------- installing ----------

def test_nothing_installed(cfg, pack):
    assert covertext.state(cfg)["state"] == "absent"


def test_install_checks_the_checksum(cfg, pack):
    covertext.install_now(cfg)
    assert covertext.state(cfg)["state"] == "ready"
    assert (cfg.data_dir / "addons" / "covertext-1" / "rapidocr" / "__init__.py").is_file()


def test_wrong_checksum_installs_nothing(cfg, pack):
    pack["data"] = _zip({"rapidocr/__init__.py": "tampered = True"})
    covertext.install_now(cfg)
    s = covertext.state(cfg)
    assert s["state"] == "failed" and "check" in s["error"]
    assert [p.name for p in (cfg.data_dir / "addons").iterdir()] == []


def test_cut_off_download_installs_nothing_and_try_again_works(cfg, pack, monkeypatch):
    good = covertext._download

    def cut(url, to, progress):
        to.write_bytes(b"PK\x03\x04half")
        raise OSError("Connection reset")
    monkeypatch.setattr(covertext, "_download", cut)
    covertext.install_now(cfg)
    assert covertext.state(cfg) | {"done": 0, "total": 0} == {"state": "failed", "error": "Connection reset", "done": 0, "total": 0}
    assert [p.name for p in (cfg.data_dir / "addons").iterdir()] == []
    monkeypatch.setattr(covertext, "_download", good)
    covertext.install_now(cfg)
    assert covertext.state(cfg)["state"] == "ready"


def test_zip_with_escaping_paths_is_refused(cfg, pack, monkeypatch):
    bad = _zip({"../../evil.py": "x"})
    pack["data"] = bad
    monkeypatch.setattr(covertext, "PACK_SHA256", {"linux-x64": hashlib.sha256(bad).hexdigest()})
    covertext.install_now(cfg)
    assert covertext.state(cfg)["state"] == "failed"
    assert not (cfg.data_dir / "evil.py").exists() and not (cfg.data_dir.parent / "evil.py").exists()
    assert [p.name for p in (cfg.data_dir / "addons").iterdir()] == []


def test_older_pack_needs_updating(cfg, pack):
    (cfg.data_dir / "addons" / "covertext-0").mkdir(parents=True)
    assert covertext.state(cfg)["state"] == "outdated"
    covertext.install_now(cfg)
    assert covertext.state(cfg)["state"] == "ready"
    assert not (cfg.data_dir / "addons" / "covertext-0").exists()


def test_remove_deletes_every_pack(cfg, pack):
    covertext.install_now(cfg)
    (cfg.data_dir / "addons" / "covertext-0").mkdir()
    covertext.remove(cfg)
    assert list((cfg.data_dir / "addons").iterdir()) == []
    assert covertext.state(cfg)["state"] == "absent"


def test_no_pack_for_this_system_is_unavailable(cfg, pack, monkeypatch):
    monkeypatch.setattr(covertext, "PACK_SHA256", {})
    assert covertext.state(cfg)["state"] == "unavailable"
    monkeypatch.setattr(covertext, "platform_key", lambda *a: None)
    assert covertext.state(cfg)["state"] == "unavailable"


def test_source_install_on_another_python_says_pip(cfg, pack, monkeypatch):
    monkeypatch.setattr(covertext, "_python_fits", lambda: False)
    monkeypatch.setattr(covertext, "_libraries_here", lambda: False)
    assert covertext.state(cfg)["state"] == "pip"
    monkeypatch.setattr(covertext, "_libraries_here", lambda: True)
    assert covertext.state(cfg)["state"] == "ready"


# ---------- reading ----------

def test_worker_reads_with_a_stub_engine(cfg, pack):
    covertext.install_now(cfg)
    boxes = covertext.read(cfg, _cover())
    assert [b.text for b in boxes] == ["VALIANT", "28th MARCH, 1964"]
    first = boxes[0]
    assert (round(first.x0, 2), round(first.y0, 2), round(first.x1, 2), round(first.y1, 2)) == (0.1, 0.04, 0.9, 0.22)
    assert covertext.read(cfg, _cover())[0].text == "VALIANT"     # the same worker answers again


def test_reading_without_the_pack_is_none(cfg, pack):
    assert covertext.read(cfg, _cover()) is None


def test_worker_that_fails_to_start_rests_ten_minutes(cfg, pack, monkeypatch):
    broken = _zip({"rapidocr/__init__.py": "raise ImportError('libonnxruntime.so: cannot open shared object file')"})
    pack["data"] = broken
    monkeypatch.setattr(covertext, "PACK_SHA256", {"linux-x64": hashlib.sha256(broken).hexdigest()})
    covertext.install_now(cfg)
    assert covertext.read(cfg, _cover()) is None
    s = covertext.state(cfg)
    assert s["state"] == "broken" and s["error"].startswith("Couldn’t start:") and "libonnxruntime" in s["error"]
    spawned = []
    monkeypatch.setattr(covertext, "_spawn", lambda *a: spawned.append(a) or pytest.fail("no new worker so soon"))
    assert covertext.read(cfg, _cover()) is None and spawned == []


def test_worker_command(cfg, pack, monkeypatch, tmp_path):
    assert covertext._command(tmp_path) == [sys.executable, "-m", "loft.covertext_worker", str(tmp_path)]
    monkeypatch.setattr(covertext, "_frozen", lambda: True)
    assert covertext._command(tmp_path) == [sys.executable, "--cover-text-worker", str(tmp_path)]


# ---------- routes ----------

def test_routes(client, cfg, pack):
    assert client.get("/api/covertext").json()["state"] == "absent"
    client.post("/api/covertext/install")
    for _ in range(50):
        if client.get("/api/covertext").json()["state"] == "ready":
            break
        time.sleep(0.05)
    assert client.get("/api/covertext").json()["state"] == "ready"
    assert client.delete("/api/covertext").json()["state"] == "absent"


def test_routes_are_admin_only(client, cfg, pack):
    from fastapi.testclient import TestClient
    client.post("/api/users", json={"username": "sam", "password": "samsamsam"})
    sam = TestClient(client.app)
    sam.post("/api/login", json={"username": "sam", "password": "samsamsam"})
    assert sam.get("/api/covertext").status_code == 403
    assert sam.post("/api/covertext/install").status_code == 403
    assert sam.delete("/api/covertext").status_code == 403


def test_the_switch_is_a_library_setting(cfg):
    assert libsettings.get_library(cfg)["cover_text"] is False
    assert libsettings.update_library(cfg, {"cover_text": True})["cover_text"] is True
    with pytest.raises(ValueError):
        libsettings.update_library(cfg, {"cover_text": "yes"})


# ---------- turning cover text into a search ----------

B = covertext.Box


def test_hints_from_a_weekly():
    boxes = [B("EVERY MONDAY", 0.95, 0.70, 0.05, 0.90, 0.08), B("VALIANT", 0.98, 0.10, 0.04, 0.90, 0.22),
             B("3p", 0.97, 0.05, 0.05, 0.10, 0.09), B("28th MARCH, 1964", 0.91, 0.50, 0.89, 0.97, 0.93),
             B("COMPANION PAPER TO", 0.4, 0.1, 0.3, 0.5, 0.33)]
    title, h = covertext.hints(boxes)
    assert title == "VALIANT"
    assert (h.year, h.month, h.number, h.series, h.publisher) == (1964, 3, "", "", "")


def test_hints_number_and_publisher():
    boxes = [B("MARVEL", 0.96, 0.02, 0.02, 0.20, 0.10), B("USAUENGERS", 0.93, 0.25, 0.03, 0.95, 0.16),
             B("#1", 0.97, 0.05, 0.14, 0.14, 0.20), B("RED HULK", 0.9, 0.3, 0.6, 0.7, 0.66)]
    title, h = covertext.hints(boxes)
    assert title == "USAUENGERS"
    assert (h.number, h.publisher, h.series) == ("1", "Marvel", "USAUENGERS")


@pytest.mark.parametrize("text,number", [("No. 12", "12"), ("Issue 7", "7"), ("Vol. 2 #12", "12"), ("#12.5", "12.5")])
def test_hints_numbers(text, number):
    assert covertext.hints([B("SPIDER", 0.99, 0.1, 0.02, 0.9, 0.2), B(text, 0.99, 0.1, 0.9, 0.3, 0.95)])[1].number == number


@pytest.mark.parametrize("text,year,month", [("March 1964", 1964, 3), ("Mar. 1964", 1964, 3), ("JUNE 2016", 2016, 6),
                                             ("1958", 1958, None), ("1899", None, None), ("12¢", None, None)])
def test_hints_dates(text, year, month):
    h = covertext.hints([B("TITLE", 0.99, 0.1, 0.02, 0.9, 0.2), B(text, 0.99, 0.1, 0.9, 0.3, 0.95)])[1]
    assert (h.year, h.month) == (year, month)


def test_hints_ignore_prices_and_low_scores():
    boxes = [B("$3.99", 0.99, 0.0, 0.0, 0.3, 0.3), B("BLURRY", 0.4, 0.1, 0.0, 0.9, 0.3), B("SAGA", 0.99, 0.3, 0.05, 0.7, 0.2)]
    assert covertext.hints(boxes)[0] == "SAGA"


def test_hints_title_at_most_six_words():
    title, _ = covertext.hints([B("ONE TWO THREE FOUR", 0.99, 0.0, 0.02, 1, 0.12), B("FIVE SIX SEVEN", 0.99, 0.0, 0.13, 1, 0.23)])
    assert title == "ONE TWO THREE FOUR FIVE SIX"


def test_hints_of_nothing():
    assert covertext.hints([]) == ("", covertext.Hints())


def test_cover_text_is_read_once_per_file(cfg, monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(covertext, "read", lambda c, image: calls.append(1) or [B("VALIANT", 0.98, 0.1, 0.04, 0.9, 0.22)])
    f = tmp_path / "a.cbz"
    f.write_bytes(b"x")
    assert covertext.cover_text(cfg, f, b"cover")[0].text == "VALIANT"
    assert covertext.cover_text(cfg, f, b"cover")[0].text == "VALIANT"
    assert len(calls) == 1
    f.write_bytes(b"changed")
    covertext.cover_text(cfg, f, b"cover")
    assert len(calls) == 2


def test_cover_text_off_means_no_reading(cfg, monkeypatch, tmp_path):
    monkeypatch.setattr(covertext, "read", lambda c, image: pytest.fail("the switch is off"))
    assert covertext.cover_hints(cfg, tmp_path / "a.cbz") is None


def test_the_published_packs_are_pinned():
    assert set(covertext.PACK_SHA256) == {"windows-x64", "macos-arm64", "linux-x64"}
    assert all(re.fullmatch(r"[0-9a-f]{64}", h) for h in covertext.PACK_SHA256.values())
    assert covertext.pack_url("windows-x64").endswith("/releases/download/covertext-1/loft-covertext-1-windows-x64.zip")
