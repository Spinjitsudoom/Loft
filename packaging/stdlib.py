"""Every module of Python's standard library, for the standalone server builds.

PyInstaller bundles only the parts of the standard library that Loft imports. The cover-text add-on
(RapidOCR, ONNX Runtime, NumPy and their friends, loaded from a folder at run time) may need others,
so the server takes the whole library, less tests, Tk and a few tools no server uses.
"""
from __future__ import annotations

import importlib.util
import os
import sys

SKIP = {"tkinter", "turtle", "turtledemo", "idlelib", "test", "ensurepip", "lib2to3", "pydoc_data", "venv",
        "this", "antigravity", "_tkinter"}
SKIP_DIRS = {"test", "tests", "idle_test", "__pycache__"}


def modules() -> list[str]:
    names: set[str] = set()
    for top in sys.stdlib_module_names:
        if top in SKIP or top.startswith("__"):
            continue
        try:
            spec = importlib.util.find_spec(top)
        except Exception:
            continue
        if spec is None:
            continue
        names.add(top)
        for location in spec.submodule_search_locations or ():
            for root, dirs, files in os.walk(location):
                dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
                rel = os.path.relpath(root, location)
                prefix = top if rel == "." else f"{top}.{rel.replace(os.sep, '.')}"
                if rel != "." and "__init__.py" in files:
                    names.add(prefix)
                names.update(f"{prefix}.{f[:-3]}" for f in files if f.endswith(".py") and f != "__init__.py")
    return sorted(names)


if __name__ == "__main__":
    found = modules()
    print(len(found), "modules, e.g.", ", ".join(m for m in found if m.startswith(("logging.", "unittest."))))
