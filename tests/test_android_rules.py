"""Loft Lite's update rules, compiled and run with plain Java (no Android needed)."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
RULES = ROOT / "android-lite" / "app" / "src" / "main" / "java" / "app" / "loft" / "UpdateRules.java"
TEST = ROOT / "tests" / "android" / "UpdateRulesTest.java"


def _jdk() -> Path | None:
    for home in (os.environ.get("JAVA_HOME"), str(Path.home() / ".local/share/android-build/jdk")):
        if home and (Path(home) / "bin" / "javac").exists():
            return Path(home) / "bin"
    found = shutil.which("javac")
    return Path(found).parent if found else None


@pytest.mark.skipif(_jdk() is None, reason="no JDK here")
def test_update_rules(tmp_path):
    bin_ = _jdk()
    sources = [str(RULES), str(TEST)]
    built = subprocess.run([str(bin_ / "javac"), "-encoding", "UTF-8", "-d", str(tmp_path), *sources],
                           capture_output=True, text=True)
    assert built.returncode == 0, built.stderr
    ran = subprocess.run([str(bin_ / "java"), "-cp", str(tmp_path), "app.loft.UpdateRulesTest"],
                         capture_output=True, text=True)
    assert ran.stdout.strip() == "ok", ran.stderr
