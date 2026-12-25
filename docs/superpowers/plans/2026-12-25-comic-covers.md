# Matching Comics by Their Cover — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Comics are matched using their cover: built-in cover comparison against Comic Vine/Metron candidates, plus an optional downloadable add-on that reads cover text to find candidates for comics with nothing else to search by.

**Architecture:** `covermatch.py` (fingerprints, comparison, the shared "which candidate" rule) is pure Pillow and is called from the inbox, autofill and the lookup route. `covertext.py` manages the add-on pack (download, checksum, unpack, state) and a long-lived worker process (`covertext_worker.py`) that runs RapidOCR from the pack; `covertext.hints()` turns what was read into search hints. Packaging gains a pack builder, a whole-stdlib frozen build, a `--cover-text-worker` entry flag and a CI smoke test.

**Tech Stack:** Python 3.14, FastAPI, SQLite, Pillow; RapidOCR + ONNX Runtime only inside the add-on pack; vanilla JS; PyInstaller; GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-12-25-comic-covers-design.md`

## Global Constraints

- Server only; desktop app and Loft Lite unchanged. No new base dependency (Pillow is already there).
- `MATCH = 10`, `DIFFERS = 22` (Hamming distance of 64-bit dHash); tunable, values recorded in the ledger.
- At most 6 comic candidates compared per comic; downloads one at a time, ≤ 1 per second per host; https only; hosts `comicvine.gamespot.com`, `metron.cloud` and their image hosts; ≤ 2 MB; must decode as an image.
- Two matches: the closest wins only if ≥ 4 closer than the next.
- Cover text alone never makes a match sure.
- Look up details never waits more than 3 s for comparisons.
- Pack: version `COVERTEXT_PACK = 1`, tag `covertext-<n>` on Spinjitsudoom/Loft, `make_latest: false`; assets `loft-covertext-<n>-{windows-x64,macos-arm64,linux-x64,linux-arm64}.zip` + `SHA256SUMS`; checksums carried in server code; installs to `<data dir>/addons/covertext-<n>/` via a temp folder + rename.
- Worker: separate process, low priority, JSON lines over stdin/stdout, exits after 5 idle minutes; a crash skips that cover and a new worker is tried after 10 minutes.
- Settings switch "Read text on comic covers", off by default; state lines verbatim: "Not installed", "Downloading… 40 of 102 MB", "Ready", "Couldn’t install: <reason>. Try again", "Needs updating for this version of Loft", and for source installs without Python 3.14 and without the libraries: "Install it with: uv pip install 'loft[covertext]'".
- Look up details line: "Comic Vine didn’t answer: <reason>" (per source). Inbox page: "Its cover says: …". Cover-mismatch reason: "Its cover doesn’t match <series> #<n>".
- Keys and passwords never reach the worker, logs or browser. Loft never changes files in books folders. Copy: sentence case, curly apostrophes.

## Review Focus

1. An archive whose first 3 pages are all credit pages, tiny, or unreadable → `cover_page` returns None and everything behaves exactly as today (Task 1 test).
2. A candidate picture URL that 404s, returns HTML, is over 2 MB or is on another host → "no comparison" for that candidate, never an error, never blocks filing (Task 1 test).
3. The worker can't start (library validation on macOS, a missing stdlib module, a damaged pack) → state says "Couldn’t start: …", inbox/autofill behave as today, the next try is ≥ 10 minutes later — no tight respawn loop (Task 3 test).
4. A pack download cut off part-way, or with the wrong checksum → nothing half-installed under `addons/`, state "Couldn’t install: …", and Try again works (Task 3 test).
5. Look up details where candidate pictures are slow → the list still arrives within ~3 s, uncompared candidates unlabelled (Task 2 test).

---

### Task 1: Cover page, fingerprints, comparison and the shared pick rule

**Files:**
- Create: `src/loft/covermatch.py`
- Modify: `src/loft/comics.py` (add `cover_page`), `src/loft/db.py` (table `cover_prints`)
- Test: `tests/test_covermatch.py`

**Interfaces:**
- Produces:
  - `comics.cover_page(path: Path) -> str | None`
  - `covermatch.file_cover(path: Path) -> bytes | None` (cover_page + read_member; None on any error; ≤ 30 MB)
  - `covermatch.fingerprint(image: bytes) -> int | None` (None if not an image)
  - `covermatch.distance(a: int, b: int) -> int`
  - `covermatch.MATCH = 10`, `covermatch.DIFFERS = 22`, `covermatch.MOST = 6`, `covermatch.GAP = 4`
  - `covermatch.compare(cfg, cover: bytes | None, cands: list[dict], budget: float | None = None) -> dict[int, int]` — keys are indexes into `cands` (only comic-source candidates with a `thumb_url`, first `MOST` distinct issues), values distances; missing key = not compared.
  - `covermatch.pick(cfg, cover: bytes | None, cands: list[dict], sure: list[dict]) -> tuple[dict | None, str]` — the chosen candidate (or None) and a reason ("" when chosen or nothing to say).
  - `covermatch._fetch(url: str) -> bytes` (the one network call; tests monkeypatch it)

- [ ] **Step 1: Write the failing tests** in `tests/test_covermatch.py` (images made with Pillow in a helper `_art(seed, size=(600, 900), border=0)` that draws a few random coloured rectangles and big text):

```python
def test_same_cover_resized_and_bordered_matches():
    a = covermatch.fingerprint(_jpeg(_art(1)))
    b = covermatch.fingerprint(_jpeg(_art(1).resize((300, 450)), quality=60))
    c = covermatch.fingerprint(_jpeg(_with_border(_art(1), 40, "white")))
    assert covermatch.distance(a, b) <= covermatch.MATCH
    assert covermatch.distance(a, c) <= covermatch.MATCH

def test_different_covers_differ():
    assert covermatch.distance(covermatch.fingerprint(_jpeg(_art(1))), covermatch.fingerprint(_jpeg(_art(2)))) >= covermatch.DIFFERS

def test_not_an_image_has_no_fingerprint():
    assert covermatch.fingerprint(b"<html>") is None

def test_cover_page_prefers_named_cover_and_skips_credits(tmp_path):
    cbz = _cbz(tmp_path, {"zz-cover.jpg": big, "001.jpg": big, "002.jpg": big})
    assert comics.cover_page(cbz) == "zz-cover.jpg"
    cbz = _cbz(tmp_path, {"000 Pyrate-DCP.jpg": big, "001.jpg": big})
    assert comics.cover_page(cbz) == "001.jpg"
    cbz = _cbz(tmp_path, {"001.jpg": tiny, "002.jpg": big})       # under 20 KB is skipped
    assert comics.cover_page(cbz) == "002.jpg"

def test_cover_page_none_when_first_three_unusable(tmp_path):
    cbz = _cbz(tmp_path, {"a-credits.jpg": big, "b-scan.jpg": big, "c.jpg": tiny, "d.jpg": big})
    assert comics.cover_page(cbz) is None
    assert covermatch.file_cover(cbz) is None

def test_compare_only_comic_candidates_up_to_six_and_remembers(cfg, monkeypatch):
    calls = []
    monkeypatch.setattr(covermatch, "_fetch", lambda url: calls.append(url) or _jpeg(_art(1)))
    cands = [_cand(i, f"https://comicvine.gamespot.com/a/{i}.jpg") for i in range(8)] + [{"source": "Hardcover", "thumb_url": "https://x/y.jpg"}]
    got = covermatch.compare(cfg, _jpeg(_art(1)), cands)
    assert sorted(got) == list(range(6)) and all(d <= covermatch.MATCH for d in got.values())
    covermatch.compare(cfg, _jpeg(_art(1)), cands)
    assert len(calls) == 6                                  # fingerprints kept in cover_prints

def test_compare_bad_pictures_are_just_not_compared(cfg, monkeypatch):
    # 404, HTML, too big, wrong host, http: never raises, no key in the result
    ...  # one candidate per case; _fetch raises OSError / returns b"<html>" / returns 3 MB
    assert covermatch.compare(cfg, _jpeg(_art(1)), cands) == {}

def test_pick_rules(cfg, monkeypatch):
    # one match → chosen even with sure=[]; sure-by-name but DIFFERS → None + "Its cover doesn’t match Valor #3";
    # two matches 2 and 5 → None ("More than one cover matches"); two matches 1 and 9 → the 1;
    # cover None → old rule: exactly one distinct sure issue chosen, else None
```

- [ ] **Step 2: Run** `bash test.sh -q tests/test_covermatch.py` — Expected: FAIL (module missing).

- [ ] **Step 3: Implement** `comics.cover_page` (spec §1: names containing `cover`, or stem `fc`/`00`/`000` win; else first of the first 3 pages not containing `credit`, `scan`, `tag`, `dcp`, `pyrate`, `zone`, `empire` and not under 20 KB) and `covermatch.py`:
  - fingerprint: decode with Pillow (`ImageOps.exif_transpose`), grayscale, trim plain borders (crop rows/columns whose pixel spread is < 12 levels from the edges, never more than 15% per side), resize to 9×8 (LANCZOS), bit = left pixel > right pixel.
  - `_fetch`: urllib with Loft's generic user agent, https only, host allow-list (`comicvine.gamespot.com`, `metron.cloud`, `static.metron.cloud`, `*.gamespot.com` image hosts), 10 s timeout, read ≤ 2 MB + 1 (over → raise), ≥ 1 s since the previous fetch to that host (module-level per-host clock and lock).
  - `cover_prints(url TEXT PRIMARY KEY, print INTEGER, fetched_at REAL)` in `db.py`; store a print as a signed 64-bit (`print - 2**64` when ≥ 2**63).
  - `compare` stops starting new downloads once `budget` seconds have passed.
  - `pick` per spec §2 "Where it's used"; distinct issues keyed `(series.casefold(), series_index, cover_year)` like `inbox._comic`.

- [ ] **Step 4: Run** `bash test.sh -q tests/test_covermatch.py` — Expected: PASS. Then tune `MATCH`/`DIFFERS` only if the generated-image tests need it; ledger the values.

- [ ] **Step 5: Commit** `git add src/loft/covermatch.py src/loft/comics.py src/loft/db.py tests/test_covermatch.py && git commit -m "Covers: fingerprints, comparison, and the rule for picking a comic"`

### Task 2: Using the comparison in the inbox, autofill and Look up details

**Files:**
- Modify: `src/loft/inbox.py` (`_comic`), `src/loft/autofill.py` (comic branch near `comic_sure(` at ~line 302), `src/loft/app.py` (`/api/lookup`), `src/loft/lookups.py` (nothing new needed beyond `errors`), `src/loft/web/js/edit.js` (`showLookup`), `src/loft/web/js/inbox.js` (pass `inbox: <row id>`), `src/loft/web/style.css`
- Test: `tests/test_inbox.py`, `tests/test_autofill.py`, `tests/test_lookups.py`, existing lookup tests in `tests/test_anilist.py`, `tests/test_openlibrary.py`

**Interfaces:**
- Consumes: `covermatch.file_cover`, `covermatch.pick`, `covermatch.compare`, `covermatch.MATCH`.
- Produces:
  - `GET /api/lookup` now returns `{"matches": [...], "unanswered": [{"source": str, "reason": str}]}`; each comic match may carry `"cover_match": true`; new optional param `inbox: int` (admins only; ignored for members) to compare against that inbox file's cover.
  - `autofill._comic_file(cfg, book_id: int) -> Path | None`.

- [ ] **Step 1: Write the failing tests:**

```python
# tests/test_inbox.py
def test_inbox_cover_match_makes_a_comic_sure(...):      # names give a guess, comic_sure fails, one candidate's cover matches → state "sure", filed
def test_inbox_cover_differs_blocks_name_sure_match(...): # comic_sure passes but cover DIFFERS → "need", reason "Its cover doesn’t match Valor #3"
def test_inbox_name_sure_comic_is_not_compared(...):      # series+number+year in the name → filed, covermatch._fetch never called
# tests/test_autofill.py
def test_autofill_comic_uses_the_cover(...)               # one cover match → filled; a DIFFERS sure match → "unsure"
# tests/test_lookups.py
def test_lookup_lists_cover_matches_first(...):           # book=<id>; the matching candidate first with cover_match True
def test_lookup_says_which_comic_source_didnt_answer(...): # Comic Vine raises LookupFailed("Comic Vine is busy"), Open Library answers → unanswered == [{"source": "Comic Vine", "reason": "Comic Vine is busy"}]
def test_lookup_does_not_wait_long_for_pictures(...):     # _fetch sleeps 2 s per picture, 6 candidates → response under 4.5 s, unlabelled ones present
def test_lookup_inbox_param_ignored_for_members(...)
```

- [ ] **Step 2: Run** `bash test.sh -q tests/test_inbox.py tests/test_autofill.py tests/test_lookups.py` — Expected: the new tests FAIL.

- [ ] **Step 3: Implement.**
  - inbox `_comic`: after `cands = lookups.search(...)`, replace the unique-sure block with `chosen, why = covermatch.pick(cfg, covermatch.file_cover(path), cands, sure)`; chosen → "sure"; `why` non-empty and no waiting/refused source → `Identity("need", ..., why)`.
  - autofill: same with the book's comic file (`_comic_file`: the first `book_files` row whose format is a comic and whose file exists).
  - `/api/lookup`: call `lookups.search(..., errors=errs)`; for comic lookups with `book` (or admin `inbox`), `compare(cfg, cover, found, budget=3)`, mark `cover_match` where ≤ MATCH, stable-sort those first; `unanswered` from `errs`. Update every existing test that reads `/api/lookup` as a list to read `["matches"]`.
  - `showLookup`: read `matches`; above the list, one `<p class="lookup-note">` per unanswered source: "<source> didn’t answer: <reason>"; a cover match's source line starts "Cover matches · ".

- [ ] **Step 4: Run** `bash test.sh -q` and `node --test tests/js/*.test.mjs` — Expected: all pass.

- [ ] **Step 5: Commit** `git commit -am "Comics: the cover decides between candidates; Look up details says who didn’t answer"`

### Task 3: The cover-text add-on: pack, worker and reading

**Files:**
- Create: `src/loft/covertext.py`, `src/loft/covertext_worker.py`
- Modify: `src/loft/libsettings.py` (`cover_text` flag, default False, in the bool keys at ~line 318), `src/loft/app.py` (routes), `pyproject.toml` (`[project.optional-dependencies] covertext = ["rapidocr>=3.10", "onnxruntime>=1.32"]`)
- Test: `tests/test_covertext.py`

**Interfaces:**
- Produces:
  - `covertext.COVERTEXT_PACK = 1`, `covertext.PACK_SHA256: dict[str, str]` (platform → hex; filled once the pack is built), `covertext.platform_key() -> str | None` (`windows-x64`, `macos-arm64`, `linux-x64`, `linux-arm64`, else None)
  - `covertext.state(cfg) -> dict` with `state` in `absent | downloading | ready | failed | outdated | unavailable | pip`, plus `done`, `total` (bytes), `error` (str)
  - `covertext.install(cfg) -> None` (starts a background thread; no-op while downloading), `covertext.remove(cfg) -> None`
  - `covertext.read(cfg, image: bytes) -> list[Box] | None` (None when not ready, worker failed, or resting after a crash)
  - `@dataclass Box: text: str; score: float; x0: float; y0: float; x1: float; y1: float` (0–1, relative to the picture)
  - Routes (admin): `GET /api/covertext` → state; `POST /api/covertext/install` → state; `DELETE /api/covertext` → state.
  - Worker protocol (`python -m loft.covertext_worker <pack dir>` or frozen `--cover-text-worker <pack dir>`): first line `{"ready": true}` or `{"error": "..."}`; then requests `{"id": n, "image": "<base64>"}` → `{"id": n, "boxes": [[text, score, x0, y0, x1, y1], ...]}` or `{"id": n, "error": "..."}`; exits on EOF or after 300 s idle.

- [ ] **Step 1: Write the failing tests** (`tests/test_covertext.py`):

```python
def test_platform_keys(monkeypatch)                  # win32/AMD64 → windows-x64; darwin/arm64 → macos-arm64; linux/aarch64 → linux-arm64; freebsd → None
def test_install_checks_the_checksum(cfg, monkeypatch)    # fake download of a small zip; right hash → state "ready", files under addons/covertext-1/
def test_wrong_checksum_installs_nothing(cfg, monkeypatch) # state "failed", error mentions the check, addons/ has no covertext-1 and no temp leftovers
def test_cut_off_download_installs_nothing(cfg, monkeypatch) # _download raises part-way → "failed"; then a good download → "ready"
def test_zip_with_escaping_paths_is_refused(cfg, monkeypatch)
def test_older_pack_reads_needs_updating(cfg)             # addons/covertext-0 exists → state "outdated"
def test_remove_deletes_every_pack(cfg)
def test_no_checksum_for_this_system_is_unavailable(cfg, monkeypatch)
def test_source_install_without_libraries_says_pip(cfg, monkeypatch)  # not frozen, Python not 3.14 → "pip"
def test_worker_reads_with_a_stub_engine(cfg, tmp_path)   # pack dir holding a stub `rapidocr` package whose RapidOCR returns fixed boxes → read() gives Box("VALIANT", ...)
def test_worker_that_fails_to_start_rests_ten_minutes(cfg, tmp_path, monkeypatch)  # stub raises on import → read() None, state error "Couldn’t start: …", second read() within 10 min spawns nothing
def test_routes_are_admin_only(client, member)
```

- [ ] **Step 2: Run** `bash test.sh -q tests/test_covertext.py` — Expected: FAIL.

- [ ] **Step 3: Implement.**
  - Download URL `https://github.com/Spinjitsudoom/Loft/releases/download/covertext-{n}/loft-covertext-{n}-{key}.zip`; reuse the host allow-list and redirect handling from `updates.py` (`DOWNLOAD_HOSTS`); cap 400 MB; stream to `addons/.covertext-{n}.part` hashing as it goes; compare with `PACK_SHA256[key]`; unzip into `addons/.covertext-{n}.tmp/` refusing absolute or `..` members; rename to `addons/covertext-{n}`; delete older `covertext-*` folders after success; progress kept in module state for `state()`.
  - `state` "pip": not frozen, `sys.version_info[:2] != (3, 14)` and `rapidocr`/`onnxruntime` not importable; if they are importable, the worker runs with no pack dir.
  - Worker manager: one process at a time under a lock; spawn `[sys.executable, "--cover-text-worker", dir]` when `getattr(sys, "frozen", False)`, else `[sys.executable, "-m", "loft.covertext_worker", dir]`; low priority (`os.nice(10)` via `preexec_fn` on POSIX, `BELOW_NORMAL_PRIORITY_CLASS` creation flag on Windows); 60 s timeout for the ready line and per picture; on crash/timeout kill it, remember `failed_at`, return None for 600 s.
  - `covertext_worker.main(argv)`: insert the pack dir at the front of `sys.path`, `from rapidocr import RapidOCR`, normalise boxes to 0–1 using the picture's size.

- [ ] **Step 4: Run** `bash test.sh -q tests/test_covertext.py` — Expected: PASS.

- [ ] **Step 5: Commit** `git add -A src/loft/covertext*.py src/loft/libsettings.py src/loft/app.py pyproject.toml uv.lock tests/test_covertext.py && git commit -m "Cover text: the add-on pack and its worker"`

### Task 4: Turning cover text into searches; Library settings and the Inbox page

**Files:**
- Modify: `src/loft/covertext.py` (`hints`, cache), `src/loft/db.py` (table `cover_text`), `src/loft/inbox.py` (`_comic` no-name branch, listing), `src/loft/autofill.py`, `src/loft/web/js/admin.js` (switch + state line), `src/loft/web/js/inbox.js` (cover text line), `src/loft/web/style.css`
- Test: `tests/test_covertext.py`, `tests/test_inbox.py`, `tests/test_autofill.py`, `tests/js/` (state line text if built by a helper)

**Interfaces:**
- Consumes: `covertext.read`, `covertext.state`, `covermatch.pick`, `comicmeta.Hints`.
- Produces:
  - `covertext.hints(boxes: list[Box]) -> tuple[str, Hints]` (title, hints with `series = title` when a number was found)
  - `covertext.cover_text(cfg, path: Path, cover: bytes) -> list[Box] | None` (spec deviation, ruled: keyed by path, because inbox files aren't book files yet; cached in `cover_text(path TEXT PRIMARY KEY, size INTEGER, mtime REAL, text TEXT, read_at REAL)`, text stored as JSON boxes; a changed size/mtime reads again)
  - inbox listing items gain `"cover_text": str` (texts joined with " · ", ≤ 120 chars, "" when none)

- [ ] **Step 1: Write the failing tests:**

```python
def test_hints_from_a_weekly():   # boxes from the spike: "VALIANT" tallest at top, "28th MARCH, 1964" → ("VALIANT", Hints(year=1964, month=3))
def test_hints_number_and_publisher():  # "USAVENGERS" top, "#1", "MARVEL" → title "USAVENGERS", number "1", publisher "Marvel", series "USAVENGERS"
def test_hints_ignore_prices_and_low_scores():  # "3p", "12¢", "$3.99", score 0.4 boxes ignored
def test_hints_title_at_most_six_words()
def test_inbox_comic_with_only_page_numbers_searches_its_cover_text(...)  # cover text ready (read monkeypatched), CV candidate whose cover matches → "sure"; same with no cover match → "need" (text alone never sure)
def test_inbox_lists_what_the_cover_says(...)              # listing item cover_text == "VALIANT · 28th MARCH, 1964"
def test_cover_text_is_read_once_per_file(...)
def test_autofill_hash_titled_comic_uses_cover_text(...)   # title 32 hex chars, no hints → searches with the cover title; filled only on a cover match
def test_cover_text_off_means_no_reading(...)              # switch off → read never called
```

- [ ] **Step 2: Run** the tests — Expected: FAIL.

- [ ] **Step 3: Implement.**
  - `hints`: boxes with score ≥ 0.6; title = boxes whose height ≥ 0.6 × the tallest box's height and `y0 < 0.34`, ordered by (y0, x0), joined with spaces and kept as read (no case changes), ≤ 6 words. Number: `#\s?(\d+(\.\d+)?)`, `\bNo\.?\s?(\d+)`, `\bIssue\s#?(\d+)`. Date: day-month-year, month-year (full or 3-letter months), else a lone 1900–2039 year. Publisher: whole-word, case-insensitive match against the spec's list; returned in its list spelling. Prices (`\d+p\b`, `\d+¢`, `\$\d`) are dropped before matching.
  - inbox `_comic`: in the "not parsed" branch, when the `cover_text` flag is on and `covertext.state(cfg)["state"] == "ready"`, read the cover; if a title or number came out, set `guess["title"]`, `hints`, reason `"Its cover says “<first 60 chars>”"`, and continue to the lookup with `sure=[]` passed to `covermatch.pick`.
  - autofill: same when the book has no series/number hints and its title is empty or 32 hex characters.
  - admin.js: under the comic sources, a checkbox "Read text on comic covers" with help text "Reads the title, number and date off a comic’s cover when it has nothing else to search by. Downloads an add-on of about 100 MB the first time." and the state line (copy from Global Constraints); turning it on saves the flag and POSTs install; while downloading, poll `GET /api/covertext` every 2 s; "Remove" when off and installed; "Try again" / "Update" buttons POST install.
  - inbox.js: under the best guess, `Its cover says: <cover_text>` when non-empty.

- [ ] **Step 4: Run** `bash test.sh -q` and `node --test tests/js/*.test.mjs` — Expected: all pass. Browser check on a throwaway server (port 4610): the switch, its state line with a stubbed pack, and the Inbox line.

- [ ] **Step 5: Commit** `git commit -am "Cover text: searches from what a cover says; the switch in Library settings"`

### Task 5: Packaging: the pack builder, frozen builds, the worker flag and CI

**Files:**
- Create: `packaging/build_covertext_pack.py`, `.github/workflows/covertext-pack.yml`, `packaging/covertext_smoke.py`
- Modify: `packaging/server_entry.py`, `packaging/build_server.py`, `packaging/windows/loft-server.spec`, `.github/workflows/release.yml`, `src/loft/updates.py`
- Test: `tests/test_updates.py`, `tests/test_server_entry.py` (or the existing entry test file)

**Interfaces:**
- Consumes: `covertext_worker.main`, `covertext.platform_key`, `COVERTEXT_PACK`.
- Produces: `python packaging/build_covertext_pack.py [--out DIR]` → `dist/loft-covertext-<n>-<key>.zip`; `python packaging/covertext_smoke.py <server exe> <pack zip>` exits 0 when the built worker reads "VALIANT" off a generated cover.

- [ ] **Step 1: Write the failing tests:** `test_entry_runs_the_worker_flag` (server_entry with argv `["x", "--cover-text-worker", dir]` calls `covertext_worker.main` and never `loft.main`); `test_update_check_ignores_non_v_tags` (a release with `tag_name` "covertext-1" is not offered as an update — pins existing behaviour).
- [ ] **Step 2: Run** them — Expected: the entry test FAILS (the updates pin may already pass; note it).
- [ ] **Step 3: Implement.**
  - `server_entry.py`: before `hand_to_tray()`, if `"--cover-text-worker"` is in argv, run the worker and exit.
  - Frozen builds include the whole standard library: hidden imports = `sorted(sys.stdlib_module_names - {"tkinter", "turtle", "turtledemo", "idlelib", "test", "ensurepip", "lib2to3", "pydoc_data", "venv", "this", "antigravity"})` that import on the build machine, in both `build_server.py` and `loft-server.spec`.
  - `build_covertext_pack.py`: `uv pip install --target <tmp>/pack --python-version 3.14 rapidocr onnxruntime` for the running platform, strip `__pycache__`, tests and `*.dist-info/RECORD`, zip as `loft-covertext-<n>-<key>.zip`, print its SHA-256.
  - `covertext_smoke.py`: unzip the pack, draw "VALIANT 1964" in 120 px with `ImageFont.load_default(size=120)` on a 800×1200 white picture, start `<exe> --cover-text-worker <dir>`, send it, require "VALIANT" in the boxes within 120 s.
  - `release.yml` server job: after building, run the pack builder and the smoke test (Linux, macOS, Windows), keep the pack zip as an artifact `covertext-<os>`.
  - `covertext-pack.yml`: `workflow_dispatch`; matrix ubuntu-22.04 (linux-x64), ubuntu-22.04-arm (linux-arm64), macos-latest, windows-latest; builds packs and uploads them as artifacts only (publishing is done by hand with `gh release create covertext-<n> --latest=false`, after the owner says so).
- [ ] **Step 4: Run** `bash test.sh -q` — Expected: all pass. Run `packaging/build_covertext_pack.py` and the smoke test locally against a source run (`python -m loft.covertext_worker`) on Linux.
- [ ] **Step 5: Commit** `git commit -am "Packaging: the cover-text pack, whole-stdlib builds, and a smoke test in CI"`

### Task 6: Version 0.2.2rc12 and notes

**Files:** `pyproject.toml`, `uv.lock`, `desktop/package.json`, `desktop/package-lock.json`, `src/loft/web/whatsnew.json`, `CHANGELOG.md`, `README.md` (comics section: cover matching, the add-on)

- [ ] **Step 1:** Bump to 0.2.2rc12 (0.2.2-rc12 in the desktop files); whatsnew entry "Comics are matched by their cover" (new: cover comparison; "Read text on comic covers" add-on; Look up details says when a source didn't answer).
- [ ] **Step 2: Run** `bash test.sh -q` and `node --test tests/js/*.test.mjs` — Expected: all pass.
- [ ] **Step 3: Commit** `git commit -am "Version 0.2.2rc12"`

## After the tasks (execution notes, not plan tasks)

1. Push `stacks-covers`; run `covertext-pack.yml`; download the four packs; put their SHA-256s into `covertext.PACK_SHA256`; commit; run the release build as a trial (`gh workflow run release.yml --ref stacks-covers`); its smoke test must pass on all three systems.
2. **Ask the owner** before publishing the `covertext-1` release (outward-facing). Until it exists, the switch shows "Couldn’t install: …".
3. Install rc12 on 192.168.0.64 (the owner asked).
