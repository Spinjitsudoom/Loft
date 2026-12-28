import io
from pathlib import Path

import pytest
from PIL import Image

from loft import comics
from loft.covers import extract_cover
from conftest import PAGE_COLOURS

ORDER = ["page1.png", "page2.png", "page10.png"]


def colour(data: bytes):
    return Image.open(io.BytesIO(data)).convert("RGB").getpixel((3, 3))


def test_cbz(tmp_path, make_cbz):
    p = make_cbz(tmp_path / "a.cbz", junk=True)
    assert comics.archive_kind(p) == "zip"
    assert comics.page_names(p) == ORDER
    assert colour(comics.read_member(p, "page2.png")) == PAGE_COLOURS["page2.png"]


def test_cb7(tmp_path, make_cb7):
    p = make_cb7(tmp_path / "a.cb7")
    assert comics.archive_kind(p) == "7z"
    assert comics.page_names(p) == ORDER
    assert colour(comics.read_member(p, "page10.png")) == PAGE_COLOURS["page10.png"]


def test_mislabelled_cbr_is_read_as_zip(tmp_path, make_cbz):
    p = make_cbz(tmp_path / "a.cbz").rename(tmp_path / "really-a-zip.cbr")
    assert comics.archive_kind(p) == "zip"
    assert comics.page_names(p) == ORDER
    assert colour(extract_cover(p, "cbr")) == PAGE_COLOURS["page1.png"]


def test_cb7_cover(tmp_path, make_cb7):
    assert colour(extract_cover(make_cb7(tmp_path / "a.cb7"), "cb7")) == PAGE_COLOURS["page1.png"]


def test_garbage(tmp_path):
    p = tmp_path / "x.cbz"
    p.write_bytes(b"this is not an archive")
    assert comics.archive_kind(p) is None
    with pytest.raises(comics.ComicError):
        comics.page_names(p)
    with pytest.raises(comics.ComicError):
        comics.read_member(p, "page1.png")


SAMPLE_RAR = Path(__file__).parent / "data" / "sample.cbr"


@pytest.mark.skipif(not SAMPLE_RAR.exists(), reason="no RAR sample (making one needs the non-free rar tool)")
def test_real_rar():
    assert comics.archive_kind(SAMPLE_RAR) == "rar"
    assert comics.page_names(SAMPLE_RAR)


# ---------- RAR on Windows: its own tar reads RAR when no other tool is installed ----------

@pytest.fixture
def rar_tools(monkeypatch):
    """rarfile's settings, put back afterwards; and a Windows folder holding tar.exe."""
    import rarfile
    for name in ("BSDTAR_TOOL", "SEVENZIP_TOOL", "UNRAR_TOOL"):
        monkeypatch.setattr(rarfile, name, getattr(rarfile, name))
    monkeypatch.setattr(rarfile, "CURRENT_SETUP", None)
    monkeypatch.setattr(comics, "_rar_ready", False)
    return rarfile


def _windows(tmp_path, monkeypatch, on_path=None):
    """A pretend Windows: tar.exe in System32, nothing on PATH unless named."""
    (tmp_path / "System32").mkdir()
    (tmp_path / "System32" / "tar.exe").write_bytes(b"")
    monkeypatch.setattr(comics.sys, "platform", "win32")
    monkeypatch.setenv("SystemRoot", str(tmp_path))
    monkeypatch.setenv("ProgramFiles", str(tmp_path / "Program Files"))
    monkeypatch.delenv("ProgramFiles(x86)", raising=False)
    monkeypatch.setattr(comics.shutil, "which", lambda name: on_path if name == "7z" else None)
    return tmp_path / "System32" / "tar.exe"


def test_windows_uses_its_own_tar_when_no_rar_tool_is_installed(tmp_path, monkeypatch, rar_tools):
    tar = _windows(tmp_path, monkeypatch)
    assert comics.rar() is rar_tools
    setup = rar_tools.tool_setup()
    cmd = setup.open_cmdline(None, r"G:\EBooks\X.cbr", r"Umbrella_#001_[Punk]\page*1?.jpg")
    # tar reads names as patterns and wants forward slashes: brackets, * and ? are escaped
    assert cmd == [str(tar), "-x", "--to-stdout", "-f", r"G:\EBooks\X.cbr",
                   r"Umbrella_#001_\[Punk\]/page\*1\?.jpg"]


def test_windows_prefers_an_installed_7zip_or_winrar(tmp_path, monkeypatch, rar_tools):
    _windows(tmp_path, monkeypatch)
    seven = tmp_path / "Program Files" / "7-Zip" / "7z.exe"
    seven.parent.mkdir(parents=True)
    seven.write_bytes(b"")
    comics.rar()
    assert rar_tools.SEVENZIP_TOOL == str(seven)
    assert rar_tools.CURRENT_SETUP is None   # rarfile picks it the usual way
    unrar = tmp_path / "Program Files" / "WinRAR" / "UnRAR.exe"
    unrar.parent.mkdir()
    unrar.write_bytes(b"")
    monkeypatch.setattr(comics, "_rar_ready", False)
    comics.rar()
    assert rar_tools.UNRAR_TOOL == str(unrar)


def test_a_rar_tool_on_path_is_left_alone(tmp_path, monkeypatch, rar_tools):
    _windows(tmp_path, monkeypatch, on_path=r"C:\Tools\7z.exe")
    comics.rar()
    assert rar_tools.BSDTAR_TOOL == "bsdtar" and rar_tools.CURRENT_SETUP is None


def test_other_systems_keep_bsdtar(tmp_path, monkeypatch, rar_tools):
    monkeypatch.setattr(comics.sys, "platform", "linux")
    monkeypatch.setattr(comics.shutil, "which", lambda name: None)
    comics.rar()
    assert rar_tools.BSDTAR_TOOL == "bsdtar" and rar_tools.CURRENT_SETUP is None
