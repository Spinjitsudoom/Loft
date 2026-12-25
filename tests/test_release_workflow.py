"""The release workflow: one tag builds every download, Loft Lite included, and publishes them only
when all of them built. (Read as text, so no YAML library is needed.)"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
RELEASE = (WORKFLOWS / "release.yml").read_text()


def job(name: str) -> str:
    """The text of one job, up to the next job."""
    m = re.search(rf"^  {name}:\n(.*?)(?=^  [a-z][\w-]*:\n|\Z)", RELEASE, re.M | re.S)
    assert m, f"no {name} job"
    return m[1]


def test_a_version_job_checks_the_tag_and_works_out_the_android_code():
    v = job("version")
    assert "pyproject.toml" in v and "GITHUB_REF_NAME" in v
    assert "10000" in v and "100" in v


def test_loft_lite_is_built_and_signed_by_the_workflow():
    a = job("android")
    assert "android-lite/build.sh" in a
    assert "secrets.ANDROID_KEYSTORE_BASE64" in a and "secrets.ANDROID_KEYSTORE_PASSWORD" in a
    assert "LOFT_KEYSTORE" in a and "loft-lite-" in a


def test_the_release_is_published_only_when_everything_built():
    r = job("release")
    needs = re.search(r"needs: \[(.*?)\]", r)[1]
    assert {"server", "desktop", "android", "version"} <= {n.strip() for n in needs.split(",")}
    assert "gh release create" in r and "--draft" not in r
    assert "SHA256SUMS.txt" in r


def test_setup_uv_is_pinned_to_a_full_version():
    for wf in WORKFLOWS.glob("*.yml"):
        for ref in re.findall(r"astral-sh/setup-uv@(\S+)", wf.read_text()):
            assert re.fullmatch(r"v\d+\.\d+\.\d+", ref), f"{wf.name}: setup-uv@{ref}"


def test_the_apk_is_no_longer_attached_by_hand():
    assert not (ROOT / "packaging" / "attach-apk.sh").exists()


def test_a_tag_without_the_signing_key_stops_the_release():
    """A Loft Lite signed with a throwaway key would be offered to every phone, and refused by all."""
    a = job("android")
    guard = re.search(r'if \[ -z "\$KEYSTORE" \] && \[ "\$\{GITHUB_REF_TYPE\}" = "tag" \].*?exit 1', a, re.S)
    assert guard, "the android job must fail a tag build when ANDROID_KEYSTORE_BASE64 is empty"


def test_windows_setup_takes_a_test_build_version():
    """Inno Setup's VersionInfoVersion takes numbers only: a test build (0.2.2rc1) gives it 0.2.2."""
    import re
    iss = (ROOT / "packaging" / "windows" / "loft-server.iss").read_text()
    build = (ROOT / "packaging" / "build_server.py").read_text()
    assert "VersionInfoVersion={#FileVersion}" in iss
    assert '/DFileVersion=' in build
    numbers = re.search(r'FILE_VERSION = re\.match\(r"([^"]+)"', build)
    assert numbers and re.match(numbers[1], "0.2.2rc1")[0] == "0.2.2"


def test_the_release_leaves_out_the_cover_text_packs():
    r = job("release")
    step = r[r.index("actions/download-artifact"):r.index("Publish the release")]
    m = re.search(r'pattern: "\{([^}]*)\}\*"', step)
    assert m, "the release downloads only named artifacts"
    kinds = {k.strip() for k in m[1].split(",")}
    assert kinds == {"server", "desktop", "android"}
    assert "covertext-${{ matrix.os }}" in job("server")      # the pack is still built and tried in CI


def test_the_cover_text_check_runs_the_unpacked_download():
    s = job("server")
    step = s[s.index("The cover-text add-on, read by the built server"):]
    step = step[:step.index("actions/upload-artifact")]
    assert "shell: bash" in step                      # the same commands on Windows
    for unpack in ("tar -xzf dist/loft-server-", "ditto -x -k dist/loft-server-", "unpack_archive"):
        assert unpack in step
    assert "covertext_smoke.py dist/try/loft-server/loft-server" in step
    assert "dist/loft-server/loft-server" not in step.replace("dist/try/loft-server/loft-server", "")
