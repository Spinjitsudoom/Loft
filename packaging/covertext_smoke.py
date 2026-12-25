"""Check that a server can read a cover with a cover-text pack (run in CI after each server build).

    python packaging/covertext_smoke.py <loft-server program, or "source"> <pack zip, or a folder holding one>

Unpacks the pack, draws a cover reading "VALIANT 1964", starts the server's reader the way Loft does
(<program> --cover-text-worker <folder>, or python -m loft.covertext_worker for "source") and needs
"VALIANT" back within two minutes.
"""
from __future__ import annotations

import base64
import io
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


def cover() -> bytes:
    im = Image.new("RGB", (800, 1200), "white")
    d = ImageDraw.Draw(im)
    d.text((60, 80), "VALIANT", fill="black", font=ImageFont.load_default(size=150))
    d.text((60, 1000), "1964", fill="black", font=ImageFont.load_default(size=90))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=92)
    return buf.getvalue()


def main(program: str, pack: str) -> int:
    pack_path = Path(pack)
    if pack_path.is_dir():
        pack_path = next(pack_path.glob("loft-covertext-*.zip"))
    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(pack_path) as z:
            z.extractall(tmp)
        command = ([sys.executable, "-m", "loft.covertext_worker", tmp] if program == "source"
                   else [program, "--cover-text-worker", tmp])
        proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")
        try:
            out, _ = proc.communicate(json.dumps({"id": 1, "image": base64.b64encode(cover()).decode()}) + "\n",
                                      timeout=120)
        except subprocess.TimeoutExpired:
            proc.kill()
            print("The reader didn’t answer within two minutes")
            return 1
    lines = [json.loads(line) for line in out.splitlines() if line.strip()]
    print("\n".join(json.dumps(line) for line in lines))
    if not lines or not lines[0].get("ready"):
        print("The reader didn’t start")
        return 1
    texts = [b[0] for line in lines[1:] for b in line.get("boxes", [])]
    if not any("VALIANT" in t.upper() for t in texts):
        print("The reader didn’t read VALIANT:", texts)
        return 1
    print("The reader read:", texts)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
