# A calmer home page and an admin Overview: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the ~19 identical home rows with a few calm sections (Continue, a daily pick beside Recently added, tiles for shelves, series and genres), and give admins an Overview at the top of Library settings with figures and 14 days of reading/listening bars.

**Architecture:** `library.home()` keeps its `{hero, hero_kind, hero_progress, rows}` shape, but returns one row per kind; tile rows carry `tiles` instead of `books`. A new `picks.py` chooses the daily pick. A new `overview.py` records reading/listening seconds from the place saves `reading._keep_place` already handles, and builds the admin figures served at `GET /api/overview`. The web app renders tiles and the pick band in `home.js` and the Overview in a new `overview.js`.

**Tech Stack:** Python 3 / FastAPI / SQLite; vanilla ES modules, no build step; pytest; `node --test`.

**Spec:** `docs/superpowers/specs/2026-12-23-cozy-home-overview-design.md`

## Global Constraints

- Vanilla JS, no build step; `style.css` is the one stylesheet; existing colours and fonts.
- Reading bars brass `#c9a27a`, listening bars teal `#4e8c8a`, stacked with listening on top; today's bar lighter.
- Caps per save: reading 300 s, listening 60 s. "Reading right now" = a place saved in the last 600 s.
- Up to 6 series tiles, up to 6 genre tiles (tags with ≥ 3 books), skipping exactly: General, Fiction, Nonfiction, Media Tie-In.
- Recently added beside the pick shows the 5 newest.
- The Overview is admins only; members never see others' reading time.
- Tests: `bash test.sh -q` (Python) and `node --test tests/js/*.test.mjs` (JS). Commit with `git -c user.email=229893545+Spinjitsudoom@users.noreply.github.com commit`, ending messages with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

- A library with no series, no tags or no shelves: those rows are absent, never an empty tile row.
- A person whose every book is started or finished: no pick row; Recently added shows full width.
- An offline device syncing a day of saves at once: time lands on the days the saves were made, and a save older than the kept place adds nothing.
- A brand-new server with no recorded time: the sentence says "Reading time is recorded from today." and the 14 bars render empty without dividing by zero.
- Someone who moved Recently added away from the pick in Home rows: each renders on its own, full width.

---

### Task 1: Record reading and listening time

**Files:**
- Create: `src/loft/overview.py`
- Modify: `src/loft/db.py` (schema: new table), `src/loft/reading.py` (`_keep_place`, lines ~59–80)
- Test: `tests/test_overview.py`

**Interfaces:**
- Produces: table `reading_time(user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, day TEXT NOT NULL, kind TEXT NOT NULL, seconds REAL NOT NULL DEFAULT 0, PRIMARY KEY (user_id, day, kind))`; `day` is `time.strftime("%Y-%m-%d", time.localtime(at))`, `kind` is `'reading'` or `'listening'`.
- Produces: `overview.record(con, user_id: int, prev_at: float | None, at: float, listening: bool) -> None`; constants `READ_CAP = 300`, `LISTEN_CAP = 60`.

- [ ] **Step 1: Write the failing tests** in `tests/test_overview.py` (fixture `people` as in `tests/test_shelves.py`; `_file` helper as there; an audiobook made by inserting a `books` row with `source='librivox'` and two `audio_tracks` rows of 600 s each, as `tests/test_librivox.py` does):

```python
def seconds(cfg, uid):
    with session(cfg.db_path) as con:
        return {(r["day"], r["kind"]): r["seconds"] for r in con.execute(
            "SELECT * FROM reading_time WHERE user_id = ?", (uid,))}

def test_reading_time_is_the_gap_between_saves(cfg, people, add):
    etta, _ = people; b = add("Book"); f = _file(cfg, b); t = 1_800_000_000
    reading.save_progress(cfg, etta.id, b, file_id=f, page=1, pages=50, at=t)
    reading.save_progress(cfg, etta.id, b, file_id=f, page=2, pages=50, at=t + 90)
    reading.save_progress(cfg, etta.id, b, file_id=f, page=3, pages=50, at=t + 90 + 3600)  # left open: capped
    day = time.strftime("%Y-%m-%d", time.localtime(t))
    assert seconds(cfg, etta.id) == {(day, "reading"): 90 + 300}

def test_first_save_and_older_saves_add_nothing(cfg, people, add):
    etta, _ = people; b = add("Book"); f = _file(cfg, b); t = 1_800_000_000
    reading.save_progress(cfg, etta.id, b, file_id=f, page=5, pages=50, at=t)
    reading.save_progress(cfg, etta.id, b, file_id=f, page=4, pages=50, at=t - 60)   # late, older
    assert seconds(cfg, etta.id) == {}

def test_listening_is_capped_at_a_minute(cfg, people):
    etta, _ = people; ab = _audiobook(cfg); t = 1_800_000_000
    reading.save_listening(cfg, etta.id, ab, track=0, seconds=10, at=t)
    reading.save_listening(cfg, etta.id, ab, track=0, seconds=25, at=t + 15)
    reading.save_listening(cfg, etta.id, ab, track=0, seconds=30, at=t + 15 + 1800)  # paused half an hour
    day = time.strftime("%Y-%m-%d", time.localtime(t))
    assert seconds(cfg, etta.id) == {(day, "listening"): 15 + 60}

def test_offline_saves_count_on_their_own_days(cfg, people, add):
    etta, _ = people; b = add("Book"); f = _file(cfg, b); t = 1_800_000_000
    for i, at in enumerate((t, t + 100, t + 86400, t + 86400 + 50)):
        reading.save_progress(cfg, etta.id, b, file_id=f, page=i, pages=50, at=at)
    d1, d2 = (time.strftime("%Y-%m-%d", time.localtime(x)) for x in (t, t + 86400))
    assert seconds(cfg, etta.id) == {(d1, "reading"): 100, (d2, "reading"): 50}
```

- [ ] **Step 2: Run** `bash test.sh -q tests/test_overview.py` — Expected: FAIL (no module `loft.overview` / no table).
- [ ] **Step 3: Implement.** Add the table to the schema in `db.py` beside `progress`. In `overview.py` write `record()`: nothing when `prev_at is None` or `at <= prev_at`; else `INSERT … ON CONFLICT(user_id, day, kind) DO UPDATE SET seconds = seconds + excluded.seconds` with `min(at - prev_at, LISTEN_CAP if listening else READ_CAP)`, dated by `at`. In `_keep_place`, read `updated_at` of the existing progress row for (user, book) before the upsert, and read `books.source` for the book; after the upsert, when `kept`, call `overview.record(con, user_id, prev, at, listening=bool(source))`.
- [ ] **Step 4: Run** `bash test.sh -q tests/test_overview.py tests/test_reading.py tests/test_librivox.py` — Expected: PASS.
- [ ] **Step 5: Commit** `git add src/loft/overview.py src/loft/db.py src/loft/reading.py tests/test_overview.py` — "Overview: record reading and listening time from place saves".

### Task 2: The Overview's figures and route

**Files:**
- Modify: `src/loft/overview.py`, `src/loft/app.py` (beside `/api/activity`, line ~426)
- Test: `tests/test_overview.py`

**Interfaces:**
- Consumes: `reading_time` (Task 1); `library.LIBRARY`; tables `books`, `book_files`, `users`, `loans`, `progress`.
- Produces: `overview.figures(cfg, now: float | None = None) -> dict` with exactly these keys:
  `books, authors, series, people` (ints), `disk_bytes` (int), `total: {"reading": s, "listening": s}`,
  `week: {"reading": s, "listening": s, "people": int}` (the 7 days ending today),
  `checked_out` (open loans), `reading_now` (distinct people with a progress save in the last 600 s),
  `days`: 14 dicts `{"day": "YYYY-MM-DD", "reading": s, "listening": s}`, oldest first, last is today.
- Produces: `GET /api/overview` → `figures(cfg)`, `Depends(admin_user)`.

- [ ] **Step 1: Write the failing tests:**
  - `test_figures_count_the_library`: three library books by authors `["A"]`, `["A","B"]`, `["C"]`, two in series "S", one file of size 1000 each; one unstarted LibriVox book and one started → `books == 4` (the started audiobook counts, the unstarted doesn't), `authors == 3 + the audiobook's authors`, `series == 1`, `people == 2`, `disk_bytes == 3000`.
  - `test_days_are_fourteen_ending_today`: seed `reading_time` rows for today, 13 days ago and 14 days ago → `len(days) == 14`, `days[-1]["day"]` is today, `days[0]` holds the 13-days-ago seconds, the 14-days-ago row is in `total` but in no day.
  - `test_week_and_now`: rows for two people within the week, one 8 days ago → `week["people"] == 2`; a progress save at `now - 30` → `reading_now == 1`; one at `now - 700` doesn't count.
  - `test_empty_server`: `figures(cfg)` on a fresh library → all zeros, `days` 14 entries of zero.
  - `test_overview_is_for_admins` (API): `client.get("/api/overview")` → 200 with key `days`; after `auth.create_user(cfg, "Sam", "longpassword")` and logging in as Sam via `/api/login` → 403.
- [ ] **Step 2: Run** `bash test.sh -q tests/test_overview.py` — Expected: FAIL (`figures` missing).
- [ ] **Step 3: Implement** `figures()`. "Books" are `books.source = '' OR id IN (SELECT book_id FROM progress)`; authors are distinct values of `json_each(books.authors)` over those; disk is `SUM(book_files.size)` over library books. Dates from `time.localtime`.
- [ ] **Step 4: Run** `bash test.sh -q tests/test_overview.py` — Expected: PASS.
- [ ] **Step 5: Commit** — "Overview: the library's figures for admins".

### Task 3: The daily pick and the new home rows

**Files:**
- Create: `src/loft/picks.py`
- Modify: `src/loft/library.py` (`home`, `_shelf_rows`, constants), `src/loft/settings.py` (`HOME_ROW_KINDS`, `_complete_rows`)
- Test: `tests/test_picks.py`; update `tests/test_library.py`, `tests/test_shelves.py`, `tests/test_settings.py`, `tests/test_reading.py`, `tests/test_statuses.py` where they assert the old one-row-per-series/tag/shelf shape.

**Interfaces:**
- Produces: `picks.daily(con, user_id: int, today: str, limit: int = 12) -> list[dict]` — book cards (`library.book_card`) each with an extra `"why"` string, today's pick first.
- Produces: `HOME_ROW_KINDS = ("continue", "pick", "recent", "shelves", "series", "genres")`.
- Produces: home rows, one per kind, in the person's order, omitted when empty:
  - `{"kind": "continue", "title": "Continue reading", "books": [...]}` (unchanged)
  - `{"kind": "pick", "title": "From your shelves today", "picks": [...]}`
  - `{"kind": "recent", "title": "Recently added", "books": [12 newest]}`
  - `{"kind": "shelves", "title": "Your shelves", "tiles": [...]}`, `{"kind": "series", "title": "Your series", "total": int, "tiles": [...]}`, `{"kind": "genres", "title": "Genres", "tiles": [...]}`
  - a tile is `{"title": str, "kind": str, "value": str, "count": int, "covers": [up to 3 cards]}` where `kind`/`value` are what `#/all?kind=…&value=…` takes today (`shelf`/shelf id, `status`/`incomplete`, `finished`/`""`, `series`/name, `tag`/name). Genre tiles carry `covers: []`.

- [ ] **Step 1: Write the failing tests** in `tests/test_picks.py`:
  - `test_shelf_books_come_first`: Etta has "Want" on Want to read and "Mine" on her shelf "Comfort", plus unstarted "Other" → the first two picks are those two (either order), with `why` "On your Want to read shelf" and "On your shelf Comfort"; "Other" follows with "You haven't started this one yet".
  - `test_next_in_a_series_you_finished`: series "S" books 1–3, book 1 finished → a pick for book 2 with why "Next in S, which you've been reading"; book 3 is not in that group.
  - `test_started_and_finished_books_are_never_picked`.
  - `test_same_pick_all_day_and_different_tomorrow`: 30 unstarted books → `daily(con, uid, "2026-12-23")` equals itself on a second call; across 10 different days the first pick isn't the same every day.
  - `test_nothing_to_pick`: everything started → `[]`, and `library.home` has no `pick` row.
  And in `tests/test_library.py`, replace `test_home_rows` with `test_home_rows_are_one_per_kind`: the same fixtures → kinds in order `["recent", "series", "genres"]` for `user=None`; `recent` has 12 books; the series row has one tile `("Saga", 3)` with covers One, Two, Ten and `total == 1` ("Alone" has one book: no tile); genres has one tile `("Horror", 4)`; a tag "General" on 5 books gives no tile; 8 series of 2 books give 6 tiles and `total == 8` (the 6 most recently added to).
  In `tests/test_settings.py`: `test_old_rows_get_pick_before_recent` — saved `[series, continue, recent(hidden), genres, shelves]` comes back with `{"kind": "pick", "visible": False}` inserted just before `recent`, matching its visibility.
- [ ] **Step 2: Run** `bash test.sh -q tests/test_picks.py tests/test_library.py tests/test_settings.py` — Expected: FAIL.
- [ ] **Step 3: Implement.** `picks.daily`: candidates are books whose status (`statuses.statuses_for`) is missing, `unread` or `want`, and that the person has no progress on. Group 1: on any of the person's shelves (Want to read wins for `why`, else the first own shelf by name); group 2: per series in which the person has a `finished` book, the lowest-`SERIES_ORDER` candidate in `LIBRARY`; group 3: candidates in `LIBRARY`. Shuffle each group with `random.Random(f"{user_id}:{today}")`, concatenate, drop repeats, cut to `limit`. `home()` passes `time.strftime("%Y-%m-%d")`. `RECENT = 12`, `SERIES_TILES = 6`, `GENRE_TILES = 6`, `CATCH_ALL_TAGS = {"General", "Fiction", "Nonfiction", "Media Tie-In"}`. `_complete_rows` inserts a missing `pick` just before `recent` with `recent`'s visibility; other missing kinds still go at the end. Then update the older tests listed under Files to the new shape.
- [ ] **Step 4: Run** `bash test.sh -q` — Expected: all pass.
- [ ] **Step 5: Commit** — "Home: one row per kind, tiles, and a daily pick".

### Task 4: The web app: home and Overview

**Files:**
- Create: `src/loft/web/js/overview.js`
- Modify: `src/loft/web/js/home.js`, `src/loft/web/js/admin.js` (top of the page, before `activityLinkHTML()`), `src/loft/web/js/settings.js` (`ROW_NAMES`), `src/loft/web/style.css`
- Test: `tests/js/overview.test.mjs`, `tests/js/home.test.mjs`

**Interfaces:**
- Consumes: the home rows (Task 3), `GET /api/overview` (Task 2).
- Produces: `overview.js` exports `duration(seconds) -> string` ("6 hr 25 min", "45 min", "0 min"), `weekSentence(figures) -> string`, `overviewHTML(figures) -> string`; `home.js` exports `homeRowsHTML(rows) -> string`.

- [ ] **Step 1: Write the failing JS tests:**
  - `duration(23100) === "6 hr 25 min"`, `duration(2700) === "45 min"`, `duration(3600) === "1 hr"`.
  - `weekSentence` for week reading 23100, listening 6900, people 2, checked_out 2, reading_now 1 → `"6 hr 25 min of reading and 1 hr 55 min of listening this week, by 2 people. 2 books are checked out, and 1 person is reading right now."`; with no listening the listening part is left out; with nothing checked out and nobody reading, the second sentence is left out; with `total` both 0 → `"Reading time is recorded from today."`
  - `overviewHTML` of an all-zero `figures` contains 14 elements with `data-day` and no `NaN`/`Infinity`.
  - `homeRowsHTML([pick, recent])` wraps both in one `.pick-band`, showing 5 recent books; `homeRowsHTML([pick, continueRow, recent])` gives no `.pick-band` and shows all 12 recent; `homeRowsHTML([recent])` alone shows all 12.
- [ ] **Step 2: Run** `node --test tests/js/*.test.mjs` — Expected: FAIL (modules/exports missing).
- [ ] **Step 3: Implement.** Home: the pick card follows the mockup (cover 120 px, title, author, `seriesLine(book)` then `why`, **Start reading** → `#/read/<id>?page=0`, or **Play** via `play(id)` for audiobooks; **Another pick** cycles `picks` in place, wrapping). Tiles: series and shelf tiles show three fanned covers (`coverHTML(card, 240)`), name and "N books", linking to `#/all?kind=…&value=…&title=…`; "All N series" links `#/stacks?by=series`; genre tiles are name and count in a 3-column grid (2 on phones). Overview: figures, sentence, 14 stacked bars scaled to the week's largest day (a 0 maximum draws no bars), each bar with `data-day`, `title` and `aria-label` "<weekday date>: N min reading, N min listening", key and "2 weeks ago"/"Today" under the ends. On phones the figures wrap three to a row and the bars narrow. Admin page fetches `/api/overview` alongside its other requests. `ROW_NAMES.pick = "From your shelves today"`.
- [ ] **Step 4: Run** `node --test tests/js/*.test.mjs` and `bash test.sh -q` — Expected: all pass.
- [ ] **Step 5: Check in a browser** on a throwaway server (port 4610), at 1280 and 390 px wide, as admin and as member: home shows the sections in order with no console errors and nothing cut off; Another pick changes the card; Library settings shows the Overview for the admin only; save places and see today's bar grow after reload.
- [ ] **Step 6: Commit** — "Home and Overview in the web app".

### Task 5: What's new

**Files:** Modify `src/loft/web/whatsnew.json`, `CHANGELOG.md` (the `0.2.2rc5` entry stays; add lines to it).

- [ ] **Step 1:** Add to the top entry: "A calmer home page: a daily pick from your shelves, and series, genres and shelves as tiles." and "Library settings opens with an Overview: the library's size and two weeks of reading and listening."
- [ ] **Step 2: Run** `node --test tests/js/whatsnew.test.mjs` — Expected: PASS.
- [ ] **Step 3: Commit** — "What's new: the home page and the Overview".
