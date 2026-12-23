"""The service worker installs only if every file in its shell list exists (cache.addAll is all or nothing)."""

import re
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "src" / "loft" / "web"


def shell_paths() -> list[str]:
    sw = (WEB / "sw.js").read_text()
    block = re.search(r"const SHELL = \[(.*?)\];\n", sw, re.S).group(1)
    named = re.search(r"\.\.\.\[(.*?)\]\.map\(\(n\) => `js/\$\{n\}\.js`\)", block, re.S).group(1)
    plain = block[:block.index("...[")]
    return [p for p in re.findall(r'"([^"]+)"', plain) if p != "./"] + \
        [f"js/{n}.js" for n in re.findall(r'"([^"]+)"', named)]


def test_every_file_the_app_keeps_offline_exists():
    paths = shell_paths()
    assert len(paths) > 40
    assert [p for p in paths if not (WEB / p).is_file()] == []
