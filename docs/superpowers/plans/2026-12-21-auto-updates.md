# Updates That Look After Themselves — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every part of Loft keeps itself up to date (server on a quiet night or, for a source copy, on **Update**; desktop on quit or by .dmg on a Mac; Lite by notification), checking every 6 hours, and a `v*` tag publishes a complete release by itself.

**Architecture:** Each part keeps its own checker, following the owner's release-and-update recipe. The server gains an in-memory quiet clock, an `auto_install` decision run by its hourly loop, and a git-checkout update path. The desktop app's decisions move into an Electron-free `updates-core.js`. Loft Lite's offer rules move into a plain-Java `UpdateRules` so they can be tested without Android; a `JobScheduler` job and a notification replace the dialog. The release workflow builds and signs the APK and publishes only when every job passed.

**Tech Stack:** Python 3 / FastAPI, Electron + electron-updater 6, Java without Gradle (`android-lite/build.sh`), GitHub Actions, pytest, `node --test`.

**Spec:** `docs/superpowers/specs/2026-12-21-auto-updates-design.md`

## Global Constraints

- Every check interval is **6 hours** (server `EVERY`, desktop, Lite job and on-open check). Desktop's first check is **15 s** after starting.
- Versions: `X.Y.Z`; a suffix (`-testN`, `rcN`, `.devN`) makes it older than `X.Y.Z`.
- Lite version code = `major*10000 + minor*100 + patch`.
- Quiet = **30 minutes** without a request other than `GET /api/notifications`, `GET /api/ping`, `GET /api/status`, `GET /api/updates`. A freshly started server counts its start as the last use.
- Night = server local clock **02:00–05:59**; after **3 days** since `ready_at`, any quiet moment; after an unattended attempt, none for **20 hours** (`auto_tried_at`).
- Setting `auto_install`, default **on**; label **Install updates by themselves**; hint "At night, once nobody has read for 30 minutes."
- Copy (exact): ready notice with the switch on "Loft {v} is ready: it installs itself tonight, or restart to update in Library settings"; activity "installed Loft {v} by itself"; git refusal "This copy has changes of its own, so it isn’t updated. Commit or undo them first."; desktop "Loft {v} is ready" / "Click to restart Loft and update now, or it updates when you close Loft."; Mac "Loft {v} is downloaded" / "Open it and drag Loft into Applications to replace this version."; Lite "Loft Lite {v} is ready. Tap to install."
- Never install to the Nexus 10 (R32D204ZH6J); Android checks run on the `api36` emulator only.
- Commits: `git -c user.email=229893545+Spinjitsudoom@users.noreply.github.com commit`, ending `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. No push, secret upload or release without the user's OK at that moment.

## Review Focus

1. A tab left open all night (polling every minute) must not keep the server "busy" — Task 1 `test_background_polls_dont_count_as_use`.
2. A failed unattended install must not retry every hour — Task 2 `test_a_failed_unattended_install_waits_20_hours`.
3. **Check for updates** off stops unattended installs even with an update downloaded — Task 2 `test_nothing_installs_when_checking_is_off`.
4. A source copy with uncommitted changes, or whose pull fails, is left exactly as it was and keeps running — Task 3 `test_a_changed_copy_isnt_pulled`, `test_a_failed_pull_doesnt_restart`.
5. An APK that isn't Loft Lite, isn't newer, or isn't the release's version is never offered; the notification is posted once per version — Task 5 `UpdateRulesTest`.

---

### Task 1: The server's quiet clock

**Files:** Modify `src/loft/updates.py` (new "quiet" section), `src/loft/app.py` (`create_app`: an HTTP middleware). Test `tests/test_updates.py`.

**Interfaces:**
- Produces: `updates.used(method: str, path: str, now: float | None = None) -> None`; `updates.quiet_for(now: float | None = None) -> float`; `updates.POLLS: frozenset[tuple[str, str]]`; `updates.QUIET = 30 * 60`. The clock starts at import.

- [ ] **Step 1: Write the failing tests**

```python
def test_background_polls_dont_count_as_use():
    updates.used("GET", "/api/books", now=1000.0)
    for path in ("/api/notifications", "/api/ping", "/api/status", "/api/updates"):
        updates.used("GET", path, now=5000.0)
    assert updates.quiet_for(now=5000.0) == 4000.0

def test_anything_else_counts_as_use():
    updates.used("PUT", "/api/books/3/progress", now=2000.0)
    assert updates.quiet_for(now=2010.0) == 10.0
    updates.used("POST", "/api/updates/check", now=2020.0)  # a poll path, but not a GET
    assert updates.quiet_for(now=2020.0) == 0.0

def test_requests_reach_the_quiet_clock(client):
    updates.used("GET", "/x", now=0.0)
    client.get("/api/notifications")
    assert updates.quiet_for() > 1000
    client.get("/api/library")
    assert updates.quiet_for() < 60
```

- [ ] **Step 2: Run** `bash test.sh tests/test_updates.py -q -k "quiet or use"` — Expected: FAIL, `module 'loft.updates' has no attribute 'used'`.
- [ ] **Step 3: Implement** the four names in `updates.py` and an `@app.middleware("http")` in `create_app` calling `updates.used(request.method, request.url.path)`.
- [ ] **Step 4: Run** `bash test.sh tests/test_updates.py -q` — Expected: all pass.
- [ ] **Step 5: Commit** — "The server notices when nobody is using it"

---

### Task 2: Installing by itself, and test-build versions

**Files:** Modify `src/loft/updates.py` (`VERSION`, `parse`, `tidy`, `EVERY`, `check`, `install`, `_tell_admins`, new `auto_install`, `UpdateChecker._loop`), `src/loft/libsettings.py`, `src/loft/web/js/updates.js`. Test `tests/test_updates.py`.

**Interfaces:**
- Consumes: `quiet_for`, `QUIET` (Task 1).
- Produces: `updates.parse(text) -> tuple | None` now 4 items: `(major, minor, patch, rank)` where rank is `(0, n)` for a suffixed build and `(1, 0)` for a release. `updates.auto_install(cfg: Config, now: float | None = None) -> bool` (True when it started an install). `check()` saves `ready_at`. State key `auto_tried_at`. `install(cfg, by=None)` logs "installed Loft {v} by itself" when `by` is None.

- [ ] **Step 1: Write the failing tests.** Helpers in the test file: `at(hour)` = `time.mktime((2026, 12, 22, hour, 0, 0, 0, 0, -1))`; fixture `installs` patches `updates.install` with `lambda cfg, by=None: calls.append(by) or "0.1.2"`; fixture `quiet` returns `set(s)` that patches `updates.quiet_for` to `lambda now=None: s`. Every test not about the three days runs `updates._save(cfg, ready_at=at(0))` after `updates.check(cfg)`, so the real date can't change the result.

```python
def test_test_builds_come_before_their_release():
    assert updates.newer("0.2.1", "0.2.1-test2") and updates.newer("0.2.1-test2", "0.2.1-test1")
    assert updates.newer("0.2.1-test1", "0.2.0") and not updates.newer("0.2.1-test1", "0.2.1")
    assert updates.parse("0.2.1rc1") < updates.parse("0.2.1")

def test_six_hours_between_checks():
    assert updates.EVERY == 6 * 3600

def test_it_installs_on_a_quiet_night(cfg, release, installs, quiet): ...       # at(3), quiet 31 min → True, installs == [None]
def test_not_during_the_day_or_while_someone_reads(cfg, release, installs, quiet): ...  # at(14) quiet → False; at(3) quiet 10 min → False
def test_after_three_days_any_quiet_moment_will_do(cfg, release, installs, quiet): ...  # ready_at = at(14) - 3*86400 - 1 → True at at(14)
def test_a_failed_unattended_install_waits_20_hours(cfg, release, installs, quiet): ...
    # True at at(3); False at at(4); False at at(3)+20h+1 (23:00); True at at(3)+24h
def test_nothing_installs_when_checking_is_off(cfg, release, installs, quiet): ...  # check_updates False → False
def test_nothing_installs_when_the_switch_is_off(cfg, release, installs, quiet): ...  # auto_install False → False
def test_nothing_to_install_means_nothing_happens(cfg, release, installs, quiet): ... # no check() → False

def test_the_auto_install_switch(cfg):
    assert libsettings.get_library(cfg)["auto_install"] is True
    with pytest.raises(ValueError):
        libsettings.update_library(cfg, {"auto_install": "yes"})

def test_admins_hear_it_installs_tonight(cfg, release):
    updates.check(cfg)
    assert admin_notes(cfg) == ["Loft 0.1.2 is ready: it installs itself tonight, or restart to update in Library settings"]

def test_an_unattended_install_is_logged_as_by_itself(cfg, release, monkeypatch):
    # updates.check(cfg); patch updates._restart_into to call its `installed` argument; updates.install(cfg); wait for the timer
    assert activity_texts(cfg)[-1] == "installed Loft 0.1.2 by itself"

def test_leftovers_of_a_test_build_update_are_cleared(cfg, windows_setup_install): ...
    # a ".Loft Server.update-0.0.9-test1" folder beside the install is removed by tidy()
```

Update `test_a_newer_release_is_downloaded_and_admins_are_told` to the new notice text.

- [ ] **Step 2: Run** `bash test.sh tests/test_updates.py -q` — Expected: the new tests FAIL.
- [ ] **Step 3: Implement.**
  - `VERSION = re.compile(r"^v?(\d{1,4})\.(\d{1,4})\.(\d{1,6})(?:[-.]?(?:test|rc|dev)(\d{1,4}))?$")`; `parse` returns the 4-tuple above. `tidy` takes the version after `.update-`, not after the last `-`.
  - `EVERY = 6 * 3600`; `check()` saves `ready_at=time.time()` together with `ready=version`.
  - `auto_install`: False unless the library has `check_updates` and `auto_install` on, `install_kind(cfg) != "git"` (Task 3 adds it; until then skip this clause), `status(cfg)["ready"]`, `quiet_for(now) >= QUIET`, `now - (auto_tried_at or 0) >= 20 * 3600`, and (`2 <= localtime(now).tm_hour < 6` or `now - ready_at >= 3 * 86400`). Then `_save(cfg, auto_tried_at=now)`, `install(cfg)`, True; a `LookupError` from `install` → False.
  - `_loop`: call `auto_install(self.cfg)` after the check, in the same `try`.
  - `_tell_admins`: the ready text depends on `get_library(cfg)["auto_install"]`.
  - `libsettings`: `"auto_install": stored.get("auto_install", True)`; add it to the on/off validation tuple.
  - `updates.js`: "Every 6 hours Loft asks GitHub…"; when `u.can_install`, a second switch `data-lib="auto_install"` with the label and hint from Global Constraints.
- [ ] **Step 4: Run** `bash test.sh -q` — Expected: all pass.
- [ ] **Step 5: Commit** — "The server installs updates by itself on a quiet night"

---

### Task 3: A source copy updates with Update

**Files:** Modify `src/loft/updates.py` (new `install_kind`, `_update_git`; `status`, `install`, `auto_install`), `src/loft/web/js/updates.js` (button label, switch hidden). Test `tests/test_updates.py`.

**Interfaces:**
- Produces: `updates.SOURCE: Path` (the folder holding `pyproject.toml`, `Path(__file__).resolve().parents[2]`); `updates.install_kind() -> str` — `"setup"` (Windows setup), `"folder"` (standalone, `can_install()`), `"git"` (`SOURCE/.git` exists, `shutil.which("git")`, not frozen), else `"other"`. `status()` gains `"how": install_kind()`, and for `"git"`: `can_install` True and `ready` = `newer`. `install()` for `"git"` calls `_update_git(version, installed)` on the timer instead of `_restart_into`.

- [ ] **Step 1: Write the failing tests.** Fixture `git_copy`: monkeypatch `updates.SOURCE` to a tmp dir with `.git/`, `install_dir` to return None, `updates.current_version` to "0.1.1", and `updates.subprocess.run` to a recorder whose answers are set per test (`status` output, `pull` return code); `updates.os.execv` recorded.

```python
def test_a_source_copy_is_told_and_offered_update(cfg, release, git_copy):
    updates.check(cfg)
    s = updates.status(cfg)
    assert s["how"] == "git" and s["ready"] is True and s["can_install"] is True
    assert git_copy.downloads == []  # the fixture's _download recorder: nothing is downloaded

def test_update_pulls_syncs_and_restarts(cfg, release, git_copy):
    updates.check(cfg); updates._update_git("0.1.2")
    assert [c[:3] for c in git_copy.calls] == [["git", "-C", str(updates.SOURCE)]] * 2 + [[git_copy.uv, "sync", "--frozen"]]
    assert git_copy.calls[1][3:] == ["pull", "--ff-only"] and git_copy.restarted

def test_a_changed_copy_isnt_pulled(cfg, release, git_copy):
    git_copy.status = " M src/loft/app.py\n"
    with pytest.raises(ValueError, match="This copy has changes of its own"):
        updates._update_git("0.1.2")
    assert len(git_copy.calls) == 1 and not git_copy.restarted

def test_a_failed_pull_doesnt_restart(cfg, release, git_copy):
    git_copy.pull_code = 1
    with pytest.raises(ValueError, match="git pull failed"):
        updates._update_git("0.1.2")
    assert not git_copy.restarted

def test_a_source_copy_never_installs_by_itself(cfg, release, git_copy, installs, quiet):
    updates.check(cfg); updates._save(cfg, ready_at=0); quiet(31 * 60)
    assert updates.auto_install(cfg, now=at(3)) is False
```

The `POST /api/updates/install` route must turn the `ValueError` into a 409 with its message; add `test_update_route_reports_a_changed_copy` through the admin client.

- [ ] **Step 2: Run** `bash test.sh tests/test_updates.py -q` — Expected: new tests FAIL.
- [ ] **Step 3: Implement.** `_update_git` runs, with `timeout=120`: `git -C SOURCE status --porcelain --untracked-files=no` (non-empty → the refusal copy), `git -C SOURCE pull --ff-only` (non-zero → `ValueError("git pull failed: …")`), then `uv sync --frozen --no-dev` in `SOURCE` with `UV_PROJECT_ENVIRONMENT=sys.prefix`, `UV_LINK_MODE=copy` (skipped when `uv` isn't found), logs the activity, `_flush_logs()`, and `os.execv(sys.argv[0], sys.argv)` (or `[sys.executable, "-m", "loft", *sys.argv[1:]]` when `argv[0]` isn't executable). Because the route must report the refusal, `install()` runs the git checks synchronously and only the restart on the timer. `check()` doesn't download for `"git"`. `updates.js`: button **Update** when `u.how === "git"`, switch hidden then. Wire the `install_kind() != "git"` clause into `auto_install`.
- [ ] **Step 4: Run** `bash test.sh -q` — Expected: all pass. Then on the test server: `systemctl --user restart loft-test`; `curl -s localhost:4545/api/ping` answers.
- [ ] **Step 5: Commit** — "A source copy of Loft updates itself with git when asked"

---

### Task 4: The desktop app updates itself

**Files:** Create `desktop/app/updates-core.js`. Rewrite `desktop/app/updater.js`. Modify `desktop/app/main.js` only where `startUpdates` is called, if its signature changes. Test `tests/js/desktop-updates.test.mjs` (new; loads the CommonJS core with `createRequire`).

**Interfaces:**
- Produces (`updates-core.js`, no Electron): `EVERY = 6*60*60*1000`; `FIRST = 15000`; `newer(a, b) -> boolean` (suffix rule from Global Constraints); `macAsset(assets, arch) -> {name, url} | null` — the asset named `Loft-<v>-mac-<arch>.dmg`; `kind(platform) -> "native" | "mac"` — `"mac"` for darwin, else `"native"` (electron-updater itself tells the Windows setup, AppImage, .deb and .rpm apart).
- `updater.js` exports `startUpdates(win, settings)` (unchanged name) returning `{ checkNow }`.

- [ ] **Step 1: Write the failing tests**

```js
test("6 hours, first check after 15 s", () => { assert.equal(core.EVERY, 21600000); assert.equal(core.FIRST, 15000); });
test("test builds come before their release", () => {
  assert.ok(core.newer("0.2.1", "0.2.1-test1")); assert.ok(!core.newer("0.2.1-test1", "0.2.1"));
  assert.ok(core.newer("v0.3.0", "0.2.9"));
});
test("the Mac update is this Mac's .dmg", () => {
  const assets = ["Loft-0.2.1-mac-arm64.dmg", "Loft-0.2.1-mac-x64.dmg", "Loft-0.2.1-mac-arm64.dmg.blockmap", "Loft-Setup-0.2.1.exe"]
    .map((name) => ({ name, browser_download_url: `https://x/${name}` }));
  assert.deepEqual(core.macAsset(assets, "arm64"), { name: "Loft-0.2.1-mac-arm64.dmg", url: "https://x/Loft-0.2.1-mac-arm64.dmg" });
  assert.equal(core.macAsset(assets, "ia32"), null);
});
test("which way each system updates", () => {
  assert.equal(core.kind("win32"), "native"); assert.equal(core.kind("linux"), "native"); assert.equal(core.kind("darwin"), "mac");
});
```

- [ ] **Step 2: Run** `node --test tests/js/desktop-updates.test.mjs` — Expected: FAIL, cannot find `updates-core.js`.
- [ ] **Step 3: Implement.** `updates-core.js` as above. `updater.js`, from the recipe: native → electron-updater with `autoDownload` and `autoInstallOnAppQuit` true, `logger = null`; on `update-downloaded`, once per version, an Electron `Notification` with the desktop copy whose click runs `quitAndInstall(true, true)`. Mac → fetch `releases/latest`, if `newer`, download `macAsset(assets, process.arch)` to `app.getPath("downloads")` via `<file>.part` then rename, `shell.openPath`, notify with the Mac copy (once per version, skip download if the file exists). Both start after `FIRST` and repeat every `EVERY`; `checkNow` runs the check at once and, when nothing is new, shows the existing "You have the newest Loft" box. Drop the `skippedUpdate` setting and the dialogs. Top comment describes the three cases.
- [ ] **Step 4: Run** `node --test tests/js/*.test.mjs` — Expected: all pass. Then `cd desktop && npm run dist:dir` builds without errors.
- [ ] **Step 5: Commit** — "The desktop app updates itself on Windows and Linux and prepares the .dmg on a Mac"

---

### Task 5: Loft Lite checks in the background and notifies

**Files:** Create `android-lite/app/src/main/java/app/loft/UpdateRules.java` (no Android imports), `android-lite/app/src/main/java/app/loft/UpdateJob.java` (`JobService`). Modify `Updater.java` (works from a `Context`, notifies), `MainActivity.java` (schedules the job, on-open check, notification permission), `AndroidManifest.xml` (`UpdateJob` service with `BIND_JOB_SERVICE`, not exported; `RECEIVE_BOOT_COMPLETED`; `POST_NOTIFICATIONS`), `android-lite/build.sh` (version code from the name; signing key and password from `LOFT_KEYSTORE` / `LOFT_KEYSTORE_PASSWORD`, defaulting to today's). Test `tests/android/UpdateRulesTest.java`, `tests/test_android_rules.py` (compiles and runs it with `javac`/`java` from `$JAVA_HOME` or `~/.local/share/android-build/jdk`; skips when neither exists). Update `test_every_part_has_the_same_version`'s regex for the new `build.sh` line if it changes.

**Interfaces:**
- Produces (`UpdateRules`, static): `long EVERY`; `boolean due(long now, long lastChecked)`; `boolean newer(String candidate, String than)` (moved from `Updater`; suffix rule); `int versionCode(String name)` (`major*10000+minor*100+patch`); `boolean offerable(String apkPackage, String apkVersionName, long apkVersionCode, String ownPackage, String releaseVersion, long installedVersionCode)`; `boolean shouldTell(String version, String lastTold)`.

- [ ] **Step 1: Write the failing test** (`UpdateRulesTest.main` throws on the first failed check and prints `ok`):

```java
check(UpdateRules.due(UpdateRules.EVERY, 0)); check(!UpdateRules.due(UpdateRules.EVERY - 1, 0));
check(UpdateRules.versionCode("0.2.1") == 201); check(UpdateRules.versionCode("1.10.3-test2") == 11003);
check(UpdateRules.offerable("app.loft.lite", "0.2.1", 201, "app.loft.lite", "0.2.1", 10));
check(!UpdateRules.offerable("com.other", "0.2.1", 201, "app.loft.lite", "0.2.1", 10));     // not ours
check(!UpdateRules.offerable("app.loft.lite", "0.2.0", 201, "app.loft.lite", "0.2.1", 10)); // not the release
check(!UpdateRules.offerable("app.loft.lite", "0.2.1", 10, "app.loft.lite", "0.2.1", 10));  // not newer
check(UpdateRules.shouldTell("0.2.1", null)); check(!UpdateRules.shouldTell("0.2.1", "0.2.1"));
check(UpdateRules.newer("0.2.1", "0.2.1-test1")); check(!UpdateRules.newer("v0.2.0", "0.2.0"));
```

- [ ] **Step 2: Run** `bash test.sh tests/test_android_rules.py -q` — Expected: FAIL, javac can't find `UpdateRules`.
- [ ] **Step 3: Implement `UpdateRules`, then wire it in.**
  - `build.sh`: `VERSION_CODE` defaults to the formula applied to `VERSION_NAME`.
  - `Updater(Context, SharedPreferences, String current)`: after the SHA check, `getPackageArchiveInfo` must pass `offerable` (installed code from `getPackageInfo(getPackageName(), 0)`). If `shouldTell` and `NotificationManager.areNotificationsEnabled()`: one notification (channel `updates`, "Updates", from API 26; app icon) whose `PendingIntent` (`FLAG_IMMUTABLE` from API 23) opens the same `ACTION_VIEW` + `UpdateFiles` URI `install()` uses; save `update_told`. If notifications aren't allowed and an `Activity` was given, the old Install / Later box. Below API 24 the notification opens the releases page.
  - `UpdateJob.onStartJob` runs `Updater` on a thread, then `jobFinished`. `MainActivity.onCreate` schedules job id 1 (`setPeriodic(UpdateRules.EVERY)`, `NETWORK_TYPE_ANY`, `setPersisted(true)`) when it isn't already pending; `onResume` runs the check when `UpdateRules.due`. On API 33+, the first time an update is ready while the app is open, request `POST_NOTIFICATIONS`.
- [ ] **Step 4: Verify.** `bash test.sh tests/test_android_rules.py -q` → PASS. `bash android-lite/build.sh` → APK built. On the `api36` emulator only: build once with `VERSION_NAME=0.2.0` and install it; with the job pointed at the real `releases/latest` (0.2.0 is there, so set the build to `0.1.9` to see an update), run `adb shell cmd jobscheduler run -f app.loft.lite 1`; Expected: one notification "Loft Lite 0.2.0 is ready. Tap to install." whose tap opens Android's installer. Running the job again posts no second notification. `adb shell dumpsys jobscheduler | grep app.loft.lite` lists the job.
- [ ] **Step 5: Commit** — "Loft Lite checks for updates in the background and offers them with a notification"

---

### Task 6: One tag publishes the release

**Files:** Modify `.github/workflows/release.yml`, `README.md` (release steps), `tests/test_updates.py` (`test_every_part_has_the_same_version` if needed). Delete `packaging/attach-apk.sh`.

**Interfaces:**
- Consumes: `build.sh`'s `VERSION_NAME`, `VERSION_CODE`, `LOFT_KEYSTORE`, `LOFT_KEYSTORE_PASSWORD` (Task 5).
- Produces: release assets as today plus `loft-lite-<version>.apk`, in `SHA256SUMS.txt`.

- [ ] **Step 1: Write the failing test** `test_the_release_workflow_publishes_everything` in `tests/test_release_workflow.py`: load the workflow with `yaml.safe_load` (PyYAML is already a test dependency? if not, parse with a regex on the text) and assert: a `version` job exists; an `android` job runs `android-lite/build.sh` and uses `secrets.ANDROID_KEYSTORE_BASE64`; the publishing job `needs` includes `server`, `desktop`, `android`; its script has no `--draft`; every `astral-sh/setup-uv@` reference is a full `vX.Y.Z`; `packaging/attach-apk.sh` doesn't exist.
- [ ] **Step 2: Run** `bash test.sh tests/test_release_workflow.py -q` — Expected: FAIL.
- [ ] **Step 3: Implement.** `version` job: read `project.version` from `pyproject.toml`, fail when a tag's name minus `v` differs, output `version` and `code` (formula, numeric patch). `android` job (`needs: [version, test]`): `actions/setup-java` temurin 17; `sdkmanager "build-tools;34.0.0" "platforms;android-34"` into `$ANDROID_HOME`; restore the keystore from `ANDROID_KEYSTORE_BASE64` to `$RUNNER_TEMP/loft.keystore` and export `LOFT_KEYSTORE` / `LOFT_KEYSTORE_PASSWORD` when the secret is set (otherwise a throwaway key in `$RUNNER_TEMP`); run `VERSION_NAME=… VERSION_CODE=… bash android-lite/build.sh`; upload `loft-lite-<version>.apk`. Rename `draft` to `release`: `needs: [version, server, desktop, android]`, `gh release create … --verify-tag` without `--draft`, still with the notes file and SHA256SUMS. Pin `astral-sh/setup-uv` to the newest full version tag (look it up with `gh api repos/astral-sh/setup-uv/releases/latest`). README: tag → wait → done; run a trial with `gh workflow run release.yml` first.
- [ ] **Step 4: Run** `bash test.sh -q` → all pass. Then, **after asking the user**, store the secrets: `base64 -w0 ~/.local/share/android-build/loft.keystore | gh secret set ANDROID_KEYSTORE_BASE64` and `gh secret set ANDROID_KEYSTORE_PASSWORD --body android`. **After asking the user to push**, run a trial: `gh workflow run release.yml --ref master`, watch it, and confirm the APK artifact is signed with the release key (`apksigner verify --print-certs` matches the local keystore's certificate).
- [ ] **Step 5: Commit** — "One tag builds and publishes the whole release, Loft Lite included"

---

### Task 7: 0.2.1

**Files:** `pyproject.toml`, `uv.lock`, `desktop/package.json`, `desktop/package-lock.json`, `android-lite/build.sh` (`VERSION_NAME` 0.2.1), `docker/zimaos.yaml`, `src/loft/web/whatsnew.json`, `CHANGELOG.md`, new `docs/releases/0.2.1.md`.

- [ ] **Step 1:** Bump every version to 0.2.1 (`test_every_part_has_the_same_version` and the whatsnew test guard it).
- [ ] **Step 2:** What's new / changelog / release notes: updates install themselves (server at night, a source copy on **Update**, desktop on close or the Mac .dmg, Lite notification); the title lookup fix. The notes say: a server updates itself from 0.2.1 on, and getting onto 0.2.1 takes one **Restart to update**; Loft Lite 0.2.0 offers 0.2.1 the old way, once.
- [ ] **Step 3:** `bash test.sh -q` and `node --test tests/js/*.test.mjs` → all pass; `systemctl --user restart loft-test`, ping 4545 → 0.2.1.
- [ ] **Step 4: Commit** — "Loft 0.2.1". Tagging waits for the user's "publish".
