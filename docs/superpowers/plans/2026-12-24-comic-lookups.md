# Comic details Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Comics get real details: Loft reads `ComicInfo.xml` and comic file names, asks Comic Vine and Metron, autofills comics only from a sure comic match, and picking a match in Look up details replaces what the match has.

**Architecture:** A new `comicmeta.py` reads what a comic file says (ComicInfo.xml, file name) and gives search hints. New `comicvine.py` and `metron.py` are lookup sources shaped like `hardcover.py`, paced and cached. `lookups.search` takes comic hints, asks comic sources first and merges the same issue from both. Autofill gets a comic sureness rule. The edit form replaces on pick and records the credit.

**Tech Stack:** Python 3 (FastAPI, sqlite3, urllib, zipfile/rarfile/py7zr), vanilla ES modules, pytest, node:test.

**Spec:** docs/superpowers/specs/2026-12-24-comic-lookups-design.md

## Global Constraints

- Comics are books with a CBZ, CBR or CB7 file (`autofill.COMICS = {"cbz","cbr","cb7"}`); nothing else asks Comic Vine or Metron.
- Comic Vine: at most one request a second; answers cached a day, volumes a week. Metron: at most 20 requests a minute; honour 429 and Retry-After.
- Neither is asked when online lookups are off or its key/account isn't saved.
- Keys and the Metron password never reach the browser, logs or exception messages (`from None` on HTTP errors, as hardcover.py does).
- Covers are fetched only from known hosts: add `comicvine.gamespot.com` (`/a/uploads/`) and `static.metron.cloud` (`/media/`) to `openlibrary.COVER_HOSTS`.
- Loft never writes to book files. Locked fields are never changed by scans or autofill.
- Credit line copy: "Details from Comic Vine" / "Details from Metron", linking to the issue's page.
- Look up details note copy: "Pick the one that matches. Its details go in the form; Save keeps them."
- Settings copy is plain; Comic Vine is "free with a Comic Vine account, for personal use".
- Version for this build: 0.2.2rc8.

## Review Focus

1. A comic whose title is common ("Batman") with no year, number or publisher known: autofill must leave it unsure, not pick the first issue. (Task 6 test `test_common_title_without_hints_stays_unsure`.)
2. A CBR/CB7 whose `ComicInfo.xml` is malformed, huge or in a sub-folder: the scan carries on with the file name. (Task 1 tests `test_broken_comicinfo_falls_back_to_the_name`, `test_comicinfo_in_a_folder_is_read`, `test_huge_comicinfo_is_ignored`.)
3. Comic Vine answering HTTP 200 with `status_code` 100 (bad key) or 107 (limited), or HTML instead of JSON: a clear message, the key never in it. (Task 2 tests.)
4. Picking a match with no authors or no date in Look up details must not blank the form's authors or date. (Task 7 test `applyMatch keeps fields the match lacks`.)
5. A book whose credit link was saved, then edited by hand: the credit stays; picking an Open Library match and saving clears it. (Task 7 tests.)

---

### Task 1: What comic files say

**Files:**
- Create: `src/loft/comicmeta.py`
- Modify: `src/loft/comics.py` (add `member_names`), `src/loft/filemeta.py` (comics branch), `src/loft/scanner.py` (one-time re-read), `src/loft/app.py` (call the re-read at startup, after migrations)
- Test: `tests/test_comicmeta.py`

**Interfaces:**
- Produces:
  - `comics.member_names(path: Path) -> list[str]`: every file in the archive (wraps `_names`).
  - `comicmeta.Hints` dataclass: `series: str = ""`, `number: str = ""`, `year: int | None = None`, `month: int | None = None`, `publisher: str = ""`, `volume: int | None = None`.
  - `comicmeta.read(path: Path) -> tuple[FileMeta, Hints]`: ComicInfo.xml first, then the file name filling what's empty. Never raises.
  - `comicmeta.hints(path: Path) -> Hints` (the second half of `read`).
  - `comicmeta.book_hints(cfg, book_id: int) -> Hints`: the book's first comic file's hints, then its stored series / series_index / publisher / published filling what's empty; empty Hints when it has no comic file.
  - `scanner.read_comics_once(cfg) -> int`: once (meta key `comic_details_read`), for each comic book, fills empty, unlocked fields from `comicmeta.read`; returns how many books changed.

- [ ] **Step 1: Write failing tests** in `tests/test_comicmeta.py`, building CBZ files with `zipfile` in `tmp_path`:
  - `test_comicinfo_gives_series_number_date_people`: ComicInfo with `<Series>Four Color</Series><Number>1203</Number><Title>The Wonderful Adventures of Pinocchio</Title><Year>1962</Year><Month>3</Month><Publisher>Dell</Publisher><Writer>Chase Craig</Writer><Penciller>Walt Kelly</Penciller><Inker>Walt Kelly</Inker><Summary>Adapted…</Summary><Genre>Disney, Fantasy</Genre><LanguageISO>en</LanguageISO>` → meta.title "The Wonderful Adventures of Pinocchio", series "Four Color", series_index 1203.0, published "1962-03", publisher "Dell", authors ["Chase Craig", "Walt Kelly"], description "Adapted…", language "en"; hints.number "1203", year 1962, month 3.
  - `test_no_title_uses_series_and_number`: only Series "Avatar" Number "4" → title "Avatar #4".
  - `test_owner_style_name`: no ComicInfo, file `The Wonderful Adventures of Pinocchio -- Four Color, Volume 2, 1962 mar -- Dell.cbz` → title "The Wonderful Adventures of Pinocchio", series "Four Color", publisher "Dell", published "1962-03", series_index None; hints.volume 2, year 1962, month 3.
  - `test_scene_style_names`: `Templars 004 (2016) (digital) (Group).cbz` → series "Templars", series_index 4.0, published "2016", title "Templars #4"; `Saga #12 (2013).cbz` → series "Saga", 12.0; `X-Men v2 012 (1992).cbz` → series "X-Men", 12.0, hints.volume 2.
  - `test_plain_name_is_just_the_title`: `Junji Ito Collection.cbz` → title "Junji Ito Collection", no series.
  - `test_comicinfo_in_a_folder_is_read`: member `Pinocchio/ComicInfo.xml` (any case) is found.
  - `test_broken_comicinfo_falls_back_to_the_name`: `<ComicInfo><Series>` (malformed) with an owner-style name → values from the name.
  - `test_huge_comicinfo_is_ignored`: a ComicInfo.xml over 1 MiB is not read (name used).
  - `test_comicinfo_wins_over_the_name`: both present, ComicInfo's Series wins, name fills only publisher when ComicInfo lacks it.
  - `test_read_file_meta_uses_comic_details`: `filemeta.read_file_meta(path, "cbz")` returns the ComicInfo title; `title_from_name` False.
  - `test_read_comics_once_fills_only_empty_unlocked_fields`: a scanned comic book with `published="1939"` and `publisher` locked-and-empty → after `read_comics_once`, published stays "1939", publisher stays "", series becomes "Four Color"; a second call returns 0.
  - `test_book_hints_prefer_the_file`: book with stored published "1939" and an owner-style file → `book_hints().year == 1962`.

- [ ] **Step 2: Run** `bash test.sh tests/test_comicmeta.py -q`. Expected: FAIL (no module `loft.comicmeta`).

- [ ] **Step 3: Implement** `comics.member_names`, `comicmeta` and the hooks.
  - ComicInfo: the first member whose basename casefolds to `comicinfo.xml`, at most 1 MiB, parsed with `xml.etree.ElementTree` (reject `<!DOCTYPE` / `<!ENTITY` before parsing). Authors: Writer then Penciller (then `Artist` if neither), split on commas, de-duplicated in order. Tags: Genre split on commas, at most 8. GTIN to `isbn` only when `filemeta.valid_isbn` accepts it. Published: YYYY, YYYY-MM or YYYY-MM-DD from Year/Month/Day.
  - Names:
    - owner style: `^(?P<title>.+?) -- (?P<series>.+?), Volume (?P<vol>\d+), (?P<year>\d{4})(?: (?P<mon>[a-z]{3}))? -- (?P<pub>.+)$` (case-insensitive month names jan–dec);
    - scene style: `^(?P<series>.+?)(?: v(?P<vol>\d+))? #?(?P<num>\d{1,4}(?:\.\d+)?) \((?P<year>\d{4})\)` with anything after ignored.
  - `filemeta.read_file_meta`: for `fmt in {"cbz","cbr","cb7"}`, return `comicmeta.read(path)[0]` (it already falls back to the name).
  - `read_comics_once` uses `scanner.locked_fields` and `editing.edit_book`-free direct `UPDATE` through `_write_book`'s column rules (only empty, unlocked columns); called in `create_app` startup in a background thread after the first scan's thread starts.

- [ ] **Step 4: Run** `bash test.sh tests/test_comicmeta.py tests/test_scanner.py tests/test_filemeta.py -q`. Expected: PASS.

- [ ] **Step 5: Commit** `git commit -m "Comics: read ComicInfo.xml and comic file names"`.

### Task 2: Comic Vine source

**Files:**
- Create: `src/loft/comicvine.py`, `tests/fixtures/comicvine/` (recorded JSON: `search_pinocchio.json`, `issue_1203.json`, `volume_four_color.json`, `volumes_avatar.json`, `issues_avatar_4.json`)
- Modify: `src/loft/libsettings.py` (`comicvine_key(cfg, stored=None) -> str`), `src/loft/openlibrary.py` (`COVER_HOSTS`)
- Test: `tests/test_comicvine.py`

**Interfaces:**
- Consumes: `comicmeta.Hints`.
- Produces:
  - `comicvine.key(cfg) -> str`
  - `comicvine.search(cfg, *, title: str, hints: Hints) -> list[dict]`: matches with `source="Comic Vine"`, `title`, `series`, `series_index` (float or None), `authors`, `published` (YYYY-MM[-DD]), `publisher`, `description`, `tags=[]`, `language=""`, `isbn=""`, `key=""`, `cover_url`, `thumb_url`, `link` (the issue's `site_detail_url`), `cover_year` (int or None, for ranking and merging).
  - `comicvine.check_key(value: str) -> None` (raises `KeyRefused`).
  - `comicvine.Limited(LookupFailed)`; `comicvine.limited() -> bool` (true while a limit answer is less than an hour old).
  - Module constants `API = "https://comicvine.gamespot.com/api"`, `GAP = 1.0` (seconds between requests), `DAY = 86400`, `WEEK = 7 * DAY`, `DETAILS = 5`.
- Assumed response shapes (confirm against a real key; differences are a Ruling): search/list `{"status_code": 1, "results": [...]}` with issue fields `id, name, issue_number, cover_date, volume{id,name}, image{original_url, medium_url, thumb_url}, site_detail_url`; issue detail adds `description, deck, person_credits[{name, role}]`; volume detail `name, start_year, publisher{name}`. Errors: `status_code` 100 bad key, 107 rate limit (HTTP may be 420).

- [ ] **Step 1: Write failing tests** (monkeypatch `comicvine._get(url) -> dict` to serve fixtures; set `comicvine.GAP = 0`):
  - `test_title_search_finds_four_color_1203`: hints year 1962 month 3 publisher "Dell", title "The Wonderful Adventures of Pinocchio" → first match series "Four Color", series_index 1203.0, publisher "Dell", published "1962-03", authors ["Chase Craig", "Walt Kelly"] (writer then penciler; inker/colorist/letterer/editor dropped), link starting `https://comicvine.gamespot.com/`, cover_url on `comicvine.gamespot.com/a/uploads/`.
  - `test_series_and_number_go_through_the_volume`: hints series "Avatar" number "4" → asks `/volumes/` then `/issues/` with `filter=volume:<id>,issue_number:4`; returns that issue.
  - `test_only_top_five_get_details`: a search with 9 results asks for at most 5 issue details.
  - `test_answers_are_cached`: the same search twice makes the requests once.
  - `test_bad_key_message_has_no_key`: status_code 100 → `KeyRefused` whose message doesn't contain the key.
  - `test_limited`: status_code 107 → `Limited`; `limited()` True; a search while limited raises `Limited` without asking.
  - `test_html_answer_is_a_failure`: `_get` raising `ValueError` → `LookupFailed`.
  - `test_lookups_off`: online lookups off → `LookupsOff`.
  - `test_cover_host_allowed`: `openlibrary.fetch_cover` accepts a `https://comicvine.gamespot.com/a/uploads/original/1/1.jpg` URL (monkeypatched fetch) and refuses `https://comicvine.gamespot.com/other/1.jpg`.

- [ ] **Step 2: Run** `bash test.sh tests/test_comicvine.py -q`. Expected: FAIL (no module).

- [ ] **Step 3: Implement.** Key goes in the `api_key` query parameter; `format=json`; `field_list` on every request; `User-Agent` `openlibrary.USER_AGENT`. A module lock enforces `GAP` between requests. Cache: dict url→(expires, value) without the key in the cache key. Rank by: title words found in issue name or "volume name + issue name" (more first), then year agreeing (±1), month, publisher, number. Description: `calibre.html_to_text`. `check_key` asks `/search/?query=batman&resources=volume&limit=1`.

- [ ] **Step 4: Run** `bash test.sh tests/test_comicvine.py tests/test_lookups.py -q`. Expected: PASS.

- [ ] **Step 5: Commit** `git commit -m "Lookups: Comic Vine for comics"`.

### Task 3: Metron source

**Files:**
- Create: `src/loft/metron.py`, `tests/fixtures/metron/` (`issues_four_color.json`, `issue_detail.json`)
- Modify: `src/loft/libsettings.py` (`metron_account(cfg, stored=None) -> tuple[str, str]`)
- Test: `tests/test_metron.py`

**Interfaces:**
- Consumes: `comicmeta.Hints`.
- Produces: `metron.key(cfg) -> tuple[str, str]` (username, password; ("","") when unset), `metron.search(cfg, *, title, hints) -> list[dict]` (same match shape as Comic Vine, `source="Metron"`, `link` = `resource_url`), `metron.check_account(user, password) -> None`, `metron.Limited`, `metron.limited() -> bool`. Constants `API = "https://metron.cloud/api"`, `PER_MINUTE = 20`, `DETAILS = 5`.
- Assumed shapes (confirm with a real account): list `{"count", "next", "results": [{id, series{name, volume, year_began}, number, issue, cover_date, image}]}`; detail adds `publisher{name}`, `title`, `name` (story titles list), `desc`, `credits[{creator, role[{name}]}]`, `resource_url`. 401/403 refused; 429 with `Retry-After`.

- [ ] **Step 1: Write failing tests** (monkeypatch `metron._get(url, auth) -> dict`; `PER_MINUTE` pacing replaced by a no-op):
  - `test_series_number_year_filters`: hints series "Four Color" number "1203" year 1962 → URL has `series_name=Four+Color&number=1203&cover_year=1962`; match series "Four Color", series_index 1203.0, publisher "Dell", authors ["Chase Craig", "Walt Kelly"] (roles Writer, Script, Penciller, Artist kept; Inker etc. dropped), link `https://metron.cloud/issue/…`.
  - `test_title_only_tries_title_as_series`: no hints, title "Avatar" → `series_name=Avatar`.
  - `test_basic_auth_header_and_no_password_in_errors`: a 401 → `KeyRefused`, message without the password; the request carries `Authorization: Basic …`.
  - `test_429_sets_limited_for_retry_after`: 429 with `Retry-After: 120` → `Limited`; `limited()` True.
  - `test_not_asked_without_account`: `key()` empty → `lookups` doesn't call it (covered in Task 4; here `search` with empty account raises `LookupFailed`).

- [ ] **Step 2: Run** `bash test.sh tests/test_metron.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** with `urllib` and a `base64` Basic header; a sliding one-minute window of request times for pacing; titles: `title` field, else first story name, else "Series #N".
- [ ] **Step 4: Run** `bash test.sh tests/test_metron.py -q`. Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "Lookups: Metron for comics"`.

### Task 4: Lookups ask comic sources first, with hints

**Files:**
- Modify: `src/loft/lookups.py`, `src/loft/app.py` (`/api/lookup`)
- Test: `tests/test_lookups.py` (append)

**Interfaces:**
- Consumes: `comicvine.search/key`, `metron.search/key`, `comicmeta.Hints`, `comicmeta.book_hints`.
- Produces:
  - `lookups.search(cfg, *, title="", author="", isbn="", comic=False, lang="", hints: Hints | None = None) -> list[dict]`
  - `lookups.COMIC_SOURCES = ("Comic Vine", "Metron")`
  - `lookups.merge_issues(matches: list[dict]) -> list[dict]`: Comic Vine and Metron matches with the same casefolded series, issue number and cover year become one (Comic Vine's values first, Metron filling what's empty, Comic Vine's `source` and `link`).
  - `/api/lookup` gains `series, number, year, month, publisher` (strings) and `book` (int, 0 = none); with `book`, `comicmeta.book_hints(cfg, book)` fills, and wins over, the passed hints.

- [ ] **Step 1: Write failing tests:**
  - `test_comic_sources_come_first`: comic=True, both keys saved (monkeypatched searches) → results start with Comic Vine, then Metron, then Open Library, AniList last.
  - `test_not_comic_never_asks_comic_sources`: comic=False → neither called.
  - `test_same_issue_from_both_is_one`: both return Four Color #1203 1962 → one match, source "Comic Vine", Metron's description used when Comic Vine's is empty.
  - `test_lookup_route_reads_the_books_file`: GET `/api/lookup?title=…&comic=true&book=<id>` for a book with an owner-style file → the hints given to `comicvine.search` have year 1962 and publisher "Dell".
- [ ] **Step 2: Run** `bash test.sh tests/test_lookups.py -q`. Expected: the four FAIL.
- [ ] **Step 3: Implement** in `_sources` (comic sources added first when `comic` and keys saved) and `search` (merge after ranking; AniList stays last).
- [ ] **Step 4: Run** `bash test.sh tests/test_lookups.py tests/test_hardcover_isbndb.py tests/test_api.py -q`. Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "Lookups: comic sources first, steered by the file"`.

### Task 5: Library settings for Comic Vine and Metron

**Files:**
- Modify: `src/loft/libsettings.py`, `src/loft/autofill.py` (`requeue_comics`), `src/loft/web/js/admin.js`
- Test: `tests/test_libsettings.py` (append), `tests/test_autofill.py` (append)

**Interfaces:**
- Produces: settings keys `comicvine_key` (40 hex characters), `metron_user`, `metron_password` (saved together; empty both = remove); `get_library()` gains `"comicvine": bool`, `"metron": bool`; `autofill.requeue_comics(cfg) -> int` (comics in state `unsure` go back to `waiting` with `tries = 0`).

- [ ] **Step 1: Write failing tests:**
  - `test_comicvine_key_checked_and_never_returned`: saving a 40-hex key calls `comicvine.check_key`; `get_library()["comicvine"]` is True and no value in the dict contains the key; a non-hex key → ValueError "That key doesn’t look right; copy it again, whole".
  - `test_metron_account_saved_together`: `metron_user` without `metron_password` → ValueError; both → `check_account` called; `get_library()["metron"]` True.
  - `test_first_comic_source_requeues_unsure_comics`: an unsure CBZ book and an unsure EPUB book; saving the first Comic Vine key → the CBZ is `waiting` with tries 0, the EPUB stays unsure; saving a second key later doesn't requeue again.
- [ ] **Step 2: Run** `bash test.sh tests/test_libsettings.py tests/test_autofill.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** In admin.js add `comicvine` to `KEY_FIELDS` with `keyForm("comicvine", lib.comicvine, "Comic Vine key", "Paste a key to add Comic Vine", "Comic Vine knows comics issue by issue: series, number, writers, artists and covers. Free with a Comic Vine account, for personal use: comicvine.gamespot.com/api, then paste the key here.")`, and a Metron form with username and password fields (`type=password`, Save and Remove), hint "Metron is an open comic database. Free: make an account at metron.cloud and enter it here."
- [ ] **Step 4: Run** the same tests. Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "Library settings: Comic Vine key and Metron account"`.

### Task 6: Autofill: comics only from a sure comic match

**Files:**
- Modify: `src/loft/autofill.py`, `src/loft/db.py` (books `details_source`, `details_link`)
- Test: `tests/test_autofill.py` (append)

**Interfaces:**
- Consumes: `lookups.search(..., hints=)`, `lookups.COMIC_SOURCES`, `comicmeta.book_hints`, `comicvine.limited`, `metron.limited`.
- Produces: `autofill.comic_sure(title: str, hints: Hints, cand: dict) -> bool`; books columns `details_source TEXT NOT NULL DEFAULT ''`, `details_link TEXT NOT NULL DEFAULT ''` (added with `ALTER TABLE` in the migrations, as other columns were).

Rule (spec section 3): title words agree (every meaningful word of Loft's title in the issue name or "series + issue name", or the other way round, using `lookups._words`); at least one of number / year (±1) / publisher agrees; none disagrees; exactly one distinct issue passes after `merge_issues`.

- [ ] **Step 1: Write failing tests:**
  - `test_pinocchio_fills_from_comic_vine`: comic book "The Wonderful Adventures of Pinocchio", owner-style file, Comic Vine returns #1203 (and a 1940 Pinocchio issue) → filled: series "Four Color", series_index 1203, publisher "Dell"; `details_source` "Comic Vine", `details_link` set; published "1939" (already set) unchanged.
  - `test_common_title_without_hints_stays_unsure`: title "Batman", no hints, two Batman issues → unsure.
  - `test_disagreeing_year_is_not_sure`: hints year 1962, match cover year 1971 → unsure.
  - `test_book_sources_dont_fill_comics_once_a_comic_source_is_set`: Comic Vine key saved, Comic Vine finds nothing, Open Library returns the novel → unsure, nothing filled.
  - `test_without_comic_sources_comics_keep_todays_rule`: no keys → Open Library match fills as before.
  - `test_limited_source_leaves_comics_waiting`: Comic Vine raises `Limited` on the first comic → it and the next comic stay `waiting` with unchanged tries; an EPUB in the same pass is still filled.
- [ ] **Step 2: Run** `bash test.sh tests/test_autofill.py -q`. Expected: the six FAIL.
- [ ] **Step 3: Implement** in `fill_book`/`run`: for comics with any comic source saved, keep only comic matches passing `comic_sure`, merged; credit columns written with the patch (through a direct UPDATE, not `editing.FIELDS`). In `run`, once a configured comic source is `limited()`, skip remaining comics this pass.
- [ ] **Step 4: Run** `bash test.sh tests/test_autofill.py -q`. Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "Autofill: comics only from a sure Comic Vine or Metron match"`.

### Task 7: Look up details replaces; the credit on the book page

**Files:**
- Modify: `src/loft/editing.py` (accept `details_source`, `details_link`), `src/loft/library.py` or wherever book detail JSON is built (return them), `src/loft/web/js/edit.js` (`applyMatch` replaces `fillEmpty` for Look up details; links in the list; note copy; `book` param), `src/loft/web/js/book.js` (use `applyMatch`, save credit and the match's cover, show the credit), `src/loft/web/js/add.js` (use `applyMatch`), `src/loft/web/style.css`
- Test: `tests/test_editing.py` (append), `tests/js/edit.test.mjs` (new; `applyMatch` must load in Node, so put it in a small DOM-free module `src/loft/web/js/match.js` operating on a plain `{name: value}` object)

**Interfaces:**
- Produces:
  - `match.js`: `export function applyMatch(values: object, c: object) -> object` (new values: every field the match has replaces; `title` kept unless empty; `series`/`series_index` from the match, else from the title as today; returns also `details_source`/`details_link` = the match's `source`/`link` when the source is Comic Vine or Metron, else `""`), `export function creditHTML(book) -> string`.
  - `editing.clean_details` accepts `details_source` in `("", "Comic Vine", "Metron")` and `details_link` empty or starting `https://comicvine.gamespot.com/` / `https://metron.cloud/` (≤ 500 chars); they aren't in `FIELDS` (not logged as edited details).
  - The Fill page (`fill.js`) keeps adding only what's missing: unchanged.

- [ ] **Step 1: Write failing tests:**
  - JS `applyMatch replaces what the match has`: values {title "T", authors "Walt Disney", published "1939"}, match {title "Other", authors ["Chase Craig","Walt Kelly"], published "1962-03", series "Four Color", series_index 1203, source "Comic Vine", link "https://comicvine.gamespot.com/x/4000-1/"} → title "T", authors "Chase Craig, Walt Kelly", published "1962-03", series "Four Color", series_index "1203", details_source "Comic Vine".
  - JS `applyMatch keeps fields the match lacks`: match without authors/published → authors and published unchanged.
  - JS `applyMatch from another source clears the credit`: match source "Open Library" → details_source "", details_link "".
  - JS `creditHTML`: book with Comic Vine link → an `<a href>` to it with text "Details from Comic Vine"; none → "".
  - Python `test_credit_fields_checked`: PATCH `details_link` "https://evil.example/" → 400; Comic Vine link saved and returned in `/api/books/{id}`; a later PATCH of only `description` keeps it.
- [ ] **Step 2: Run** `node --test tests/js/edit.test.mjs` and `bash test.sh tests/test_editing.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Hidden inputs `details_source`, `details_link` in the edit form; `readDetails` returns them; `changedDetails` includes them. When the picked match has `cover_url` and the book's cover isn't locked, Save posts `/books/{id}/cover/lookup` after the PATCH. Lookup list: "From Comic Vine"/"From Metron" is a link (`target=_blank rel="noreferrer noopener"`) to `c.link`; the list note uses the Global Constraints copy. `showLookup` passes `book` (the book id) when known. Book page shows `creditHTML(b)` under the details.
- [ ] **Step 4: Run** `node --test tests/js/*.test.mjs` and `bash test.sh -q`. Expected: PASS.
- [ ] **Step 5: Browser check** on a throwaway server (port 4610, copy of the test library, lookups off; Comic Vine search monkeypatched is not possible there, so check: the list note copy with lookups on and Open Library, picking replaces the date, Save keeps it, credit absent). Expected: no console errors at 1280 and 390 px.
- [ ] **Step 6: Commit** `git commit -m "Look up details: picking a match replaces what it has; credit for comic sources"`.

### Task 8: Version 0.2.2rc8 and notes

**Files:** `pyproject.toml`, `uv.lock`, `desktop/package.json`, `desktop/package-lock.json`, `src/loft/web/whatsnew.json`, `CHANGELOG.md`

- [ ] **Step 1:** Bump to 0.2.2rc8 (desktop `0.2.2-rc8`); add What's new items: "Comic details from Comic Vine and Metron" (add a key or account in Library settings), "Comics tell Loft about themselves" (ComicInfo.xml and file names), "Picking a match fills the form" (replaces what it has; Save keeps it).
- [ ] **Step 2:** `bash test.sh -q` and `node --test tests/js/*.test.mjs`. Expected: all pass.
- [ ] **Step 3: Commit** `git commit -m "Loft 0.2.2rc8: comic details (test build)"`.
