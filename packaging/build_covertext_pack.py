"""Build the cover-text add-on pack for the system this runs on.

    python packaging/build_covertext_pack.py [--out DIR]

Installs RapidOCR and ONNX Runtime (with OpenCV, NumPy and the rest they need, and the reading models)
into a folder for this Python (3.14) and system, and zips it as loft-covertext-<n>-<system>.zip, the
file a server downloads when the admin switches on "Read text on comic covers". Prints its SHA-256,
which goes into loft.covertext.PACK_SHA256.
"""
from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from loft.covertext import COVERTEXT_PACK, platform_key  # noqa: E402

REQUIREMENTS = ["rapidocr>=3.10,<4", "onnxruntime>=1.32,<2"]


def build(out: Path) -> Path:
    key = platform_key()
    if key is None:
        raise SystemExit("There’s no cover-text pack for this system")
    if sys.version_info[:2] != (3, 14):
        raise SystemExit("Build the pack with Python 3.14, as the servers are")
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        pack = Path(tmp) / "pack"
        subprocess.run(["uv", "pip", "install", "--python", sys.executable, "--target", str(pack), "--no-cache",
                        "--quiet", *REQUIREMENTS], check=True)
        for cache in pack.rglob("__pycache__"):
            shutil.rmtree(cache, ignore_errors=True)
        zipped = out / f"loft-covertext-{COVERTEXT_PACK}-{key}.zip"
        with zipfile.ZipFile(zipped, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for f in sorted(p for p in pack.rglob("*") if p.is_file()):
                z.write(f, f.relative_to(pack).as_posix())
    digest = hashlib.sha256(zipped.read_bytes()).hexdigest()
    zipped.with_name(zipped.name + ".sha256").write_text(f"{digest}  {zipped.name}\n")
    print(f"{zipped.name}: {zipped.stat().st_size // 1_000_000} MB, sha256 {digest}")
    return zipped


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(ROOT / "dist" / "covertext"))
    build(Path(parser.parse_args().out))
