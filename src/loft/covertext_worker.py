"""Reads the text on comic covers, in a process of its own (started by loft.covertext).

    python -m loft.covertext_worker <pack folder>      (a standalone server: loft-server --cover-text-worker <folder>)

The pack folder holds RapidOCR, ONNX Runtime and their models, built for this system. The worker says
{"ready": true} (or {"error": ...}) once the engine is loaded, then answers one JSON line per picture:
{"id": n, "image": "<base64>"} -> {"id": n, "boxes": [[text, score, x0, y0, x1, y1], ...]}, the box
corners as fractions of the picture's width and height. It ends when stdin closes, or after 5 idle
minutes.
"""
from __future__ import annotations

import base64
import io
import json
import select
import sys

IDLE = 300


def _say(message: dict) -> None:
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()


def _boxes(engine, image: bytes) -> list:
    from PIL import Image
    with Image.open(io.BytesIO(image)) as im:
        width, height = im.size
    result = engine(image)
    out = []
    for text, score, box in zip(result.txts or (), result.scores or (), result.boxes if result.boxes is not None else ()):
        xs = [float(p[0]) for p in box]
        ys = [float(p[1]) for p in box]
        out.append([str(text), float(score), min(xs) / width, min(ys) / height, max(xs) / width, max(ys) / height])
    return out


def _next_line() -> str | None:
    """The next request, or None when stdin closed or nothing came for IDLE seconds."""
    if sys.platform != "win32":
        ready, _, _ = select.select([sys.stdin], [], [], IDLE)
        if not ready:
            return None
    line = sys.stdin.readline()
    return line or None


def main(argv: list[str]) -> int:
    folder = argv[0] if argv else ""
    if folder:
        sys.path.insert(0, folder)
    try:
        from rapidocr import RapidOCR
        engine = RapidOCR()
    except BaseException as e:  # a damaged pack, a library the system can't load
        _say({"error": f"{type(e).__name__}: {e}"})
        return 1
    _say({"ready": True})
    while (line := _next_line()) is not None:
        try:
            request = json.loads(line)
            rid = request.get("id")
            _say({"id": rid, "boxes": _boxes(engine, base64.b64decode(request["image"]))})
        except Exception as e:
            _say({"id": locals().get("rid"), "error": f"{type(e).__name__}: {e}"})
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
