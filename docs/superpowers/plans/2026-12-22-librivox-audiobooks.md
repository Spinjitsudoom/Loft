# LibriVox audiobooks Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Anyone signed in searches LibriVox on a Listen page and plays a recording at once, streamed from archive.org, with a player bar that keeps playing across Loft and a place saved on the server.

**Architecture:** A LibriVox recording someone opens is kept as a `books` row with `source = 'librivox'` and its chapters in `audio_tracks`; library-wide lists leave such rows out through one shared SQL condition. A listening place is stored in the existing `progress` table (file_id 0, page = chapter), so statuses, loans, Continue and the Activity log work unchanged. The web app gets `js/listen.js` (page), `js/player.js` (bar outside `#app`) and `js/audio.js` (pure helpers).

**Tech Stack:** Python 3.14, FastAPI, SQLite, urllib (archive.org and LibriVox JSON), Pillow (covers), vanilla ES modules, HTML `<audio>`, Media Session API, node:test.

**Spec:** `docs/superpowers/specs/2026-12-22-librivox-audiobooks-design.md`

## Global Constraints

- Audio is never stored or passed through by Loft: `<audio src>` is the archive.org address.
- The server only asks `archive.org` (search, metadata, cover) and `librivox.org` (summary, readers), with `User-Agent: Loft/0.1 (self-hosted ebook library)`, timeout 15 s; failures give a message for people, never a hang.
- LibriVox routes answer 404 while online lookups are off in Library settings.
- A LibriVox book never appears in library-wide lists: home's Recently added, series and genre rows; `/api/books` with no kind or with series, tag, author, or status `unread`; search; the stacks; sections; the library check; autofill; the upload duplicate check; the tag list in Library settings.
- A LibriVox book is never removed by a scan or by taking a folder out of the library.
- No build step in the web app; the service worker's shell list names every new js file, and its cache name moves to `loft-shell-v11`.
- The version for the test build is `0.2.2-test1` (a `-testN` build counts as older than its release, so `0.2.1-test1` would be replaced by 0.2.1 overnight).

## Review Focus

1. A scan run after an audiobook is kept: the audiobook and everyone's place in it survive (Task 1 test `test_scan_keeps_audiobooks`).
2. archive.org items with odd data: no MP3 files, a `length` given as `mm:ss` or `h:mm:ss`, a missing `creator`, a list where a string was expected (Task 2 tests `test_item_*`).
3. A saved place past the end of a chapter, a chapter number out of range, or a speed of 0 or 100 (Task 3 test `test_listening_rejects_*`).
4. LibriVox's own API down or unmatched while archive.org works: the book is still kept, without readers (Task 2 test `test_keep_without_librivox_api`).
5. Two people pressing Play on the same new recording at once: one book, not two (Task 2 test `test_keep_twice_gives_one_book`, unique index).

---

### Task 1: Storage and the library boundary

**Files:**
- Modify: `src/loft/db.py` (MIGRATIONS, SCHEMA, `migrate`)
- Modify: `src/loft/library.py`, `src/loft/browse.py`, `src/loft/check.py`, `src/loft/autofill.py`, `src/loft/uploads.py`, `src/loft/scanner.py`, `src/loft/libsettings.py`
- Test: `tests/test_audiobooks.py`

**Interfaces:**
- Produces: columns `books.source TEXT NOT NULL DEFAULT ''`, `books.source_id TEXT`; unique index `books_source` on `(source, source_id) WHERE source != ''`, created in `migrate()` after the columns exist (SCHEMA runs before migrations on old databases); table `audio_tracks(book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE, number INTEGER NOT NULL, title TEXT NOT NULL, seconds REAL NOT NULL, url TEXT NOT NULL, readers TEXT NOT NULL DEFAULT '[]', PRIMARY KEY(book_id, number))`.
- Produces: `library.LIBRARY = "books.source = ''"` (queries that alias books as `b` use `LIBRARY_B = "b.source = ''"`); `book_card()` gains `"audio": bool(row["source"])`.
- Produces (test helper in `tests/test_audiobooks.py`): `add_audiobook(cfg, title="The Secret Garden", tracks=3, seconds=600) -> int` inserting a `source='librivox'` row with tracks and no files.

- [ ] **Step 1: Write failing tests**: `test_audiobook_left_out_of_library_lists` (with one ebook from the `add` fixture and one audiobook: `/api/home` rows, `/api/books`, `/api/books?kind=status&value=unread`, `/api/search?q=garden`, `/api/stacks`, `library.search`, `check.report`, the autofill queue, `uploads` duplicate lookup by title never contain the audiobook id; the ebook is present where it should be); `test_audiobook_on_personal_lists` (after `statuses.set_status(..., "reading")` it is in `/api/books?kind=status&value=reading` and on a shelf it's put on); `test_scan_keeps_audiobooks` (`scan(cfg)` twice, and removing a books folder through `PATCH /api/library`, leave the audiobook and its tracks); `test_book_card_says_audio`; `test_migration_adds_source_to_old_database` (a database made with the old `books` table gets the columns and the index).
- [ ] **Step 2: Run** `bash test.sh tests/test_audiobooks.py -q`. Expected: FAIL (no `source` column).
- [ ] **Step 3: Implement**: migration and table; `LIBRARY` added to each library-wide query listed in Global Constraints (the scanner's and libsettings' "books with no files" deletes get `AND b.source = ''`; `check.py`'s title-from-name pass too; `uploads` duplicate check; `browse._books`, `browse.sections_report`; `autofill` queue insert; library `_search_index` rows and its signature).
- [ ] **Step 4: Run** `bash test.sh -q`. Expected: all pass.
- [ ] **Step 5: Commit** `Audiobooks: kept apart from the library's own lists`.

### Task 2: librivox.py: search, a recording, keeping it

**Files:**
- Create: `src/loft/librivox.py`
- Modify: `tests/conftest.py` (the autouse `offline` fixture refuses `librivox._get`)
- Test: `tests/test_librivox.py` (canned JSON in the test file)

**Interfaces:**
- Produces: `search(cfg, q: str, page: int = 1) -> dict` → `{"results": [{"item", "title", "authors": [str], "seconds": float|None, "language": str, "book_id": int|None}], "page": int, "more": bool}`; 20 a page; no words → the most downloaded. Cached in memory for a day by `(q.casefold().strip(), page)`.
- Produces: `keep(cfg, item: str) -> int` (book id; the kept one if it exists). Raises `LookupFailed` (from `openlibrary`) with a message for people, `LookupsOff` when lookups are off, `ValueError` for an item that isn't a LibriVox recording.
- Produces: `_get(url: str, limit: int) -> bytes` (the one network call, faked in tests), `ITEM = re.compile(r"^[A-Za-z0-9._-]{1,100}$")`.
- Consumes: `covers.store_cover`, `covers.spine_colours`, `calibre.html_to_text`, `scanner.sort_title`.

Search URL: `https://archive.org/advancedsearch.php` with `q=collection:librivoxaudio AND (title:(w1 AND w2) OR creator:(w1 AND w2))` (words: letters, digits and apostrophes only; up to 8), `fl[]=identifier,title,creator,runtime,language`, `sort[]=downloads desc`, `rows=20`, `page`, `output=json`. `runtime` is `h:mm:ss` or `mm:ss`.

Keep: `https://archive.org/metadata/<item>`; must have `metadata.collection` containing `librivoxaudio` (else ValueError). Tracks: files with `format == "64Kbps MP3"`, ordered by `track` (number before `/`) then name, `title` (falls back to the file name without extension), `length` (seconds or `mm:ss`/`h:mm:ss`), url `https://archive.org/download/<item>/<quoted name>`. No tracks → LookupFailed("That recording has no chapters to play"). Cover: the largest `format == "JPEG"` file, stored with `store_cover` (a failed cover keeps the book without one). Then LibriVox's API `https://librivox.org/api/feed/audiobooks/?title=<title without a leading The/A/An>&format=json&extended=1`, the entry whose `url_iarchive` ends with `/<item>`: its `description` (plain text) and each section's readers' `display_name` by section number; any failure leaves the archive.org description and no readers. Book row: title, sort_title, authors (creator split on `;`), author_sort, description, language, `title_from_name = 0`, `added_at`, `updated_at`; inserted with `ON CONFLICT DO NOTHING` on the unique index, then read back.

- [ ] **Step 1: Write failing tests**: `test_search_asks_archive_for_words_in_title_or_author` (URL contains `collection:librivoxaudio`, both words, `downloads desc`; results parsed, `seconds` from `9:08:12` is 32892); `test_search_marks_kept_books`; `test_search_is_cached`; `test_search_without_words_lists_the_most_listened`; `test_item_tracks_in_order_with_lengths` (`mm:ss`, seconds strings, `track` like `"3/22"`); `test_item_without_mp3s_is_refused`; `test_item_outside_librivox_is_refused`; `test_item_odd_metadata` (creator missing or a list, description a list); `test_keep_stores_book_tracks_cover_readers`; `test_keep_without_librivox_api`; `test_keep_twice_gives_one_book`; `test_lookups_off_refuses`; `test_slow_archive_gives_a_message` (the faked `_get` raises `TimeoutError` → `LookupFailed`).
- [ ] **Step 2: Run** `bash test.sh tests/test_librivox.py -q`. Expected: FAIL (no module).
- [ ] **Step 3: Implement** `librivox.py`.
- [ ] **Step 4: Run** `bash test.sh -q`. Expected: all pass.
- [ ] **Step 5: Commit** `LibriVox: search and keep recordings from archive.org`.

### Task 3: Routes and the listening place

**Files:**
- Modify: `src/loft/reading.py`, `src/loft/library.py` (`get_book`), `src/loft/app.py`
- Test: `tests/test_audiobooks.py`

**Interfaces:**
- Produces: `reading.save_listening(cfg, user_id, book_id, *, track: int, seconds: float, speed: float = 1.0, at: float | None = None) -> dict` (the place). Stored in `progress` with `file_id = 0`, `page = track` (0-based), `pages = number of tracks`, `position = (seconds of earlier tracks + seconds) / total`, `locator = {"track", "seconds", "speed"}`, `finished = track is the last and seconds >= its length - FINISH_SLACK` (`FINISH_SLACK = 10`). Same newer-wins rule, `read_now` and `loans.reading` as `save_progress` (shared through one private helper). `ValueError` for a track out of range, non-finite seconds, speed outside 0.5–3; seconds are clamped to the track's length; LookupError when the book isn't an audiobook.
- Produces: `get_book()` adds `"source"` and, for audiobooks, `"audio": {"seconds": total, "tracks": [{"number", "title", "seconds", "url", "readers": [str]}], "place": {"track", "seconds", "speed", "finished"} | None}`.
- Produces routes: `GET /api/librivox/search?q=&page=` and `POST /api/librivox/{item}` → `{"book_id"}` (signed in; 404 while lookups are off; 502 LookupFailed; 400 ValueError); `PUT /api/books/{id}/listening` body `{track, seconds, speed, at?}` → the place; `/api/me` gains `"listen": bool` (lookups on). `POST /api/books/{id}/merge` refuses an audiobook on either side (400).

- [ ] **Step 1: Write failing tests**: `test_listening_saves_place_and_starts_reading` (status Reading, a loan out, Continue on `/api/home` includes it with `audio: true`); `test_listening_to_the_end_finishes_and_returns`; `test_listening_older_save_loses`; `test_listening_rejects_bad_places` (track -1, track 9 of 3, seconds NaN, speed 0, speed 100 → 400; on an ebook → 404); `test_book_page_has_audio_and_place`; `test_librivox_routes_off_with_lookups` (404); `test_librivox_routes` (search and keep with `librivox._get` faked); `test_me_says_listen`; `test_merge_refuses_audiobooks`; `test_ebook_progress_route_refuses_audiobook` (PUT /progress with file 0 → 404).
- [ ] **Step 2: Run** `bash test.sh tests/test_audiobooks.py -q`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `bash test.sh -q`. Expected: all pass.
- [ ] **Step 5: Commit** `Audiobooks: listening places, the book's chapters and the LibriVox routes`.

### Task 4: The web app: Listen page, player bar, audiobook pages

**Files:**
- Create: `src/loft/web/js/audio.js` (pure helpers), `src/loft/web/js/player.js`, `src/loft/web/js/listen.js`
- Modify: `src/loft/web/index.html` (`<div id="player" hidden></div>` after `#app`; symbols `i-headphones`, `i-play`, `i-pause`, `i-back15`, `i-fwd30`, `i-moon`, `i-prev`, `i-next`), `js/main.js` (route `listen`, top-bar Listen link when `state.me.listen`, player started once signed in), `js/book.js` (audiobook page: Listen/Resume button, chapter list with readers, no Save file buttons, no Edit layout), `js/home.js` (audio cards and the hero link to the book page, hero button Resume plays), `js/cover.js` (`coverHTML` adds the headphones badge when `book.audio`), `style.css` (from the approved mockup: `.player`, `.rec-*`, `.listen-*`, `.chapters`), `sw.js` (shell list, `loft-shell-v11`)
- Test: `tests/js/audio.test.mjs`

**Interfaces:**
- Produces (`audio.js`): `clock(seconds) -> "m:ss" | "h:mm:ss"`; `lengthText(seconds) -> "9 h 08" | "52 min"`; `leftText(audio, place) -> "3 h 12 left" | "Finished"`; `bookFraction(tracks, track, seconds) -> 0..1`; `nextSpeed(speed) -> number` cycling `[1, 1.25, 1.5, 1.75, 2, 0.75]`; `SLEEP = [15, 30, 60, "chapter"]`.
- Produces (`player.js`): `startPlayer()` (once; restores the last book from `localStorage` `loft-listening` without playing); `play(bookId, {track, seconds} = {})` (loads `/api/books/{id}` when it's another book); `playerState()`. Saves through `PUT /listening` every 15 s while playing, on pause, on changing chapter, on `pagehide`/`visibilitychange` hidden (`fetch(..., {keepalive: true})`); the next chapter starts on `ended`; Media Session metadata and handlers `play`, `pause`, `seekbackward` (15), `seekforward` (30), `previoustrack`, `nexttrack`, `seekto`; sleep timer pauses at the time or at the chapter's end.
- Consumes: Task 3 routes and `get_book` fields.

- [ ] **Step 1: Write failing tests** in `tests/js/audio.test.mjs` for every `audio.js` function (`clock(75) === "1:15"`, `clock(3725) === "1:02:05"`, `lengthText(32892) === "9 h 08"`, `lengthText(3120) === "52 min"`, `bookFraction` with tracks of 100/200/300 s at track 1, 50 s is `150/600`, `nextSpeed(2) === 0.75`, `nextSpeed(0.75) === 1`, `leftText` for a finished place is `"Finished"`).
- [ ] **Step 2: Run** `node --test tests/js/audio.test.mjs`. Expected: FAIL (no module).
- [ ] **Step 3: Implement** `audio.js`, then the page, bar, book page and the rest, following the mockup in `.superpowers/brainstorm/1901245-1797972611/content/` (listen-mock.css/js).
- [ ] **Step 4: Run** `node --test tests/js/*.test.mjs` and `bash test.sh -q`. Expected: all pass.
- [ ] **Step 5: Check in a browser** (Playwright, throwaway server on 4610 with real network to archive.org), desktop 1280×800 and phone 390×844: search "garden", Play, the bar plays (`audio.currentTime` advances), skip 30, change chapter, reload: the place is kept; a member (not admin) can do all of it; no console errors; nothing cut off.
- [ ] **Step 6: Commit** `Audiobooks: the Listen page and a player that keeps playing`.

### Task 5: Test build 0.2.2-test1 on the Windows server

**Files:**
- Modify: `pyproject.toml`, `desktop/package.json` (version `0.2.2-test1`), `uv.lock`, `src/loft/web/whatsnew.json` (0.2.2 entry), `CHANGELOG.md`

- [ ] **Step 1:** Set the versions; `bash test.sh -q` and `node --test tests/js/*.test.mjs` pass (the whatsnew test accepts the entry).
- [ ] **Step 2: Commit** `Loft 0.2.2-test1: audiobooks from LibriVox (test build)`.
- [ ] **Step 3:** Push the branch `audiobooks` and run the Release workflow by hand on it (a trial publishes nothing); download the Windows server setup artifact.
- [ ] **Step 4:** Copy it to the Windows server (192.168.0.64, ssh as Etienne with `~/.ssh/id_ed25519_loftpc`) and run it with `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP-`. Expected: `http://192.168.0.64:4545/api/ping` says `0.2.2-test1`; `/api/librivox/search?q=garden` answers when signed in (checked by the person, whose password Claude doesn't have).
