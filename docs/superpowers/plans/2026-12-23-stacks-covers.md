# Stacks: covers with a pull-out — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The stacks show bigger covers with the details sliding out beside the chosen one, the spine code is gone, and books with no cover get one from Open Library in the background.

**Architecture:** Server: strip the spine palette from `covers.py` and its callers; a new `coverfinder.py` job (woken after each scan, like autofill) finds covers by ISBN read from the book's file, else by a sure Open Library title match, and stores them with `editing.set_cover`. Web: `stacks.js` renders covers only; a cover is a button, and clicking it inserts the details panel after it.

**Tech Stack:** Python 3 / FastAPI / SQLite; vanilla ES modules and CSS (no build step); pytest, `node --test`, Playwright for the browser check.

**Spec:** `docs/superpowers/specs/2026-12-23-stacks-covers-design.md`

## Global Constraints

- Covers on the shelf: **184 px** wide (computer), **150 px** (phone, `max-width: 700px`). Shelf rows **304 px**, phone **256 px**.
- Never replace a cover a book has; skip books whose `locked` holds `"cover"`; skip audiobooks (anything outside `library.LIBRARY`).
- The cover job runs only while `online_lookups` is on (whether or not autofill is); it stops a pass at `LookupsOff`.
- ISBN cover requests at least **4 s** apart (`PAUSE = 4.0` between books). URL: `https://covers.openlibrary.org/b/isbn/<isbn>-L.jpg?default=false`.
- A book not found is tried again after **30 days** (`RETRY = 30 * 24 * 3600`).
- Activity: one entry per pass that found any, kind `loft.covers`, text `found covers for N books` / `found a cover for 1 book`.
- `books.spine_colors` stays in the schema, unused. No migration.
- Home rows, book pages and the reader are untouched.
- Each change to web files bumps the shell cache in `src/loft/web/sw.js` (`loft-shell-v13` → `loft-shell-v14`).

## Review Focus

1. A book whose file can't be opened (moved, unreadable) while reading its ISBN: the job skips to the title search, never stops the pass. → test in Task 2.
2. Open Library down mid-pass (`LookupFailed`): the pass stops without recording a try, so the book is tried next time. → test in Task 2.
3. A cover set by an admin, or by autofill, between the job choosing a book and storing its find: the existing cover wins. → test in Task 2.
4. An Open Library "cover" that isn't a picture (HTML error page, empty body): treated as not found, not stored. → test in Task 2.
5. The stacks with a book that has no cover at all yet: the drawn cover shows, and the pull-out still opens. → checked in Task 3's browser pass.

---

### Task 1: Remove the spines from the server

**Files:**
- Modify: `src/loft/covers.py` (delete `spine_palette`, `spine_colours`, `fill_spines`, `SpineFiller`, `SPINE_RECIPE` and imports only they use)
- Modify: `src/loft/editing.py:175-188`, `src/loft/scanner.py:151-161`, `src/loft/librivox.py:306-309`, `src/loft/autofill.py:333`, `src/loft/app.py:183,478` (stop computing/writing `spine_colors`; stop starting `SpineFiller`)
- Modify: `src/loft/library.py:47` (drop `"spine"` from `book_card`)
- Modify: `src/loft/browse.py` (drop `size`, `pages` and the `page_info` join; fix the module docstring)
- Test: `tests/test_covers.py`, `tests/test_library.py`, `tests/test_stacks.py`, `tests/test_autofill.py:241-249`, `tests/test_backups.py:479-…`

**Interfaces:**
- Produces: `book_card(row)` without `"spine"`; stacks books without `size`/`pages`. `editing.set_cover(cfg, book_id, image)` unchanged in signature.

- [ ] **Step 1: Write the failing tests** — replace the spine tests:
  - `tests/test_library.py`: delete `test_book_card_carries_the_spine`; in the expected card at line 39 remove `"spine": None`, and add `assert "spine" not in card`.
  - `tests/test_stacks.py`: rename `test_each_book_knows_its_size_for_its_spine` → `test_each_stacks_book_carries_what_its_pull_out_shows`, asserting `{"id", "title", "authors", "series", "series_index", "color", "has_cover", "section", "progress"} <= set(book)` and `not {"size", "pages", "spine"} & set(book)`.
  - `tests/test_covers.py`: delete the `spine_palette` / `spine_colours` / `fill_spines` tests and their imports; add `def test_covers_has_no_spine_palette(): assert not hasattr(covers, "spine_colours") and not hasattr(covers, "SpineFiller")`.
  - `tests/test_autofill.py`: `test_undoing_a_filled_cover_clears_its_spine_palette` → `test_undoing_a_filled_cover_clears_it`, keeping only the `has_cover`/`cover_color` assertions.
  - `tests/test_backups.py`: delete `test_a_restored_library_gets_its_spine_colours_straight_away`.
- [ ] **Step 2: Run** `bash test.sh -q tests/test_library.py tests/test_stacks.py tests/test_covers.py` — Expected: FAIL (`spine` still in the card, `size` in the stacks book, `spine_colours` still exists).
- [ ] **Step 3: Remove the code** listed under Files. `store_cover` keeps returning the cover colour; callers write `has_cover`/`cover_color` only.
- [ ] **Step 4: Run** `bash test.sh -q` and `uvx ruff check src tests --select F,B007,E9` — Expected: all pass, lint clean (no unused imports left behind).
- [ ] **Step 5: Commit** — `Stacks: the spines' palette and colouring job removed`.

### Task 2: Find missing covers on Open Library

**Files:**
- Create: `src/loft/coverfinder.py`
- Modify: `src/loft/db.py` (new table), `src/loft/openlibrary.py` (ISBN cover helper), `src/loft/scanner.py:395,412` (own and wake the finder after autofill), `src/loft/app.py` (wake it when online lookups are switched on, if that route exists for autofill; else leave)
- Test: `tests/test_coverfinder.py`

**Interfaces:**
- Consumes: `autofill.is_sure(title, authors, cand) -> bool`; `titles.search_title(title) -> str`; `openlibrary.search(cfg, title=, author=) -> list[dict]` (each with `cover_url` or None); `openlibrary.fetch_cover(cfg, url) -> bytes`; `filemeta.read_file_meta(path, fmt) -> FileMeta` (`.isbn`); `editing.check_image(bytes)` (raises `ValueError`); `editing.set_cover(cfg, book_id, image)`; `activity.record(con, kind, text, details=)`.
- Produces:
  - Table `cover_search(book_id INTEGER PRIMARY KEY REFERENCES books(id) ON DELETE CASCADE, tried_at REAL NOT NULL, found INTEGER NOT NULL DEFAULT 0)`.
  - `openlibrary.cover_by_isbn(cfg, isbn: str) -> bytes | None` — `None` on 404; raises `LookupsOff` / `LookupFailed` like `fetch_cover`.
  - `coverfinder.wanting(cfg, now: float | None = None) -> list[int]` — ids, oldest first, of books in `LIBRARY` with `has_cover = 0`, no `"cover"` lock, autofill state not `'waiting'`, and no `cover_search` row newer than `RETRY`.
  - `coverfinder.isbn_of(cfg, book_id) -> str` — the first valid ISBN from the book's EPUB/MOBI/AZW/AZW3 files; `""` if none or unreadable.
  - `coverfinder.run(cfg, pause: float = PAUSE) -> int` — covers found this pass.
  - `coverfinder.CoverFinder(cfg)` with `.trigger()` and `.running`, same shape as `autofill.AutoFiller`.

- [ ] **Step 1: Write the failing tests** in `tests/test_coverfinder.py` (fake `openlibrary._get` per URL, and `openlibrary.search`; `pause=0`):
  - `test_book_without_cover_gets_one_by_isbn` — a book whose EPUB carries ISBN `9780545393539`; the fake serves a JPEG at `…/b/isbn/9780545393539-L.jpg?default=false`; after `run`, `has_cover == 1` and `run` returned 1.
  - `test_no_isbn_uses_a_sure_title_match` — no ISBN; `search` returns a match `is_sure` accepts with `cover_url="https://covers.openlibrary.org/b/id/5-L.jpg?default=false"`; the cover is stored.
  - `test_unsure_match_is_not_used` — `search` returns a different title; `has_cover` stays 0, and a `cover_search` row with `found = 0` exists.
  - `test_books_with_a_cover_or_a_cover_lock_or_audio_are_left_alone` — three books (has cover; `locked = '["cover"]'`; `source='librivox'`): `wanting` is empty.
  - `test_not_found_is_tried_again_after_30_days` — `wanting(cfg, now=t+29*86400)` excludes it, `now=t+31*86400` includes it.
  - `test_lookups_off_does_nothing` — `online_lookups` off: `run` returns 0, no `cover_search` rows.
  - `test_open_library_down_stops_without_recording` — `_get` raises `OSError`: `run` returns 0 and there is no `cover_search` row (Review Focus 2).
  - `test_unreadable_file_falls_back_to_the_title` — the book's file path doesn't exist: `isbn_of` returns `""`, and the title search still runs (Review Focus 1).
  - `test_a_cover_set_meanwhile_wins` — make the fake `_get` set the book's cover via `editing.set_cover` before answering; afterwards the stored cover is the admin's (compare `cover_color`) (Review Focus 3).
  - `test_not_a_picture_is_not_found` — ISBN URL answers `b"<html>"`: `has_cover` stays 0, row `found = 0` (Review Focus 4).
  - `test_a_pass_that_finds_covers_logs_once` — two books found: exactly one `activity` row, kind `loft.covers`, text `found covers for 2 books`.
  - `test_waiting_for_autofill_is_skipped` — a book with `autofill.state = 'waiting'` isn't in `wanting`.
- [ ] **Step 2: Run** `bash test.sh -q tests/test_coverfinder.py` — Expected: FAIL (`No module named 'loft.coverfinder'`).
- [ ] **Step 3: Implement.** `RETRY = 30 * 24 * 3600`, `PAUSE = 4.0`. Per book in `run`: ISBN first (`cover_by_isbn`), then `openlibrary.search(title=search_title(title), author=first author)` filtered by `is_sure`, first with a `cover_url` → `fetch_cover`. Check the bytes with `editing.check_image` (bad → not found). Before storing, re-read `has_cover`/`locked` and store only if still `0` and unlocked. Record `cover_search` for each book decided (found or not); on `LookupFailed`/`OSError` stop the pass without recording; on `LookupsOff` stop. Sleep `pause` between books. Log the activity entry once at the end if any were found. Scanner: `self.finder = CoverFinder(cfg)`, triggered right after `self.filler.trigger()`; the finder's loop waits for `self.filler.running` to go false before each pass (check every second) so the two don't race on new books.
- [ ] **Step 4: Run** `bash test.sh -q` — Expected: all pass.
- [ ] **Step 5: Commit** — `Missing covers found on Open Library in the background`.

### Task 3: The stacks show covers with a pull-out

**Files:**
- Modify: `src/loft/web/js/stacks.js` (covers only; button faces; pull-out without a second cover; no view switch, no fitting)
- Delete: `src/loft/web/js/spines.js`, `tests/js/spines.test.mjs`
- Modify: `src/loft/web/js/titles.js` (delete `spineTitle`), `tests/js/titles.test.mjs` (delete its tests)
- Modify: `src/loft/web/style.css` (delete `.spine*`, `.stacks-view` rules; new face and pull-out sizes)
- Modify: `src/loft/web/sw.js` (`loft-shell-v14`; drop `spines.js` from the shell list), `src/loft/web/whatsnew.json` + `CHANGELOG.md` (add to the 0.2.2 entry: "The stacks show bigger covers; click one to see its details beside it." and "Books without a cover get one from Open Library.")

**Interfaces:**
- Consumes: stacks books from Task 1 (no `size`/`pages`/`spine`).
- Produces: markup — each book `button.face[data-book][aria-expanded]` holding `coverHTML(b, 480)`; after the chosen one, `div.pulled[data-pulled]` holding `.pulled-text` (title, author, series line or nothing, reading line) and `.pulled-actions` (Read/Continue/Read again, About).

- [ ] **Step 1: Write the failing check** — `node --test tests/js/*.test.mjs` with `spines.test.mjs` deleted and the `spineTitle` tests removed, plus a grep guard: `! grep -rn "spines.js\|spineTitle\|data-view" src/loft/web` — Expected now: the grep finds matches (FAIL).
- [ ] **Step 2: Rewrite the rendering.** `renderStacks` drops `state.view`, the `[data-view]` handlers, `fitSpines`, `thickness`, `spineHTML`, the `phone` listener; `shelfHTML(c)` maps every book to the face button. `remembered()` keeps only `by`. Click/Enter/Space on a face: as today's spine handler (put back others, toggle, insert panel after it, scroll into view); Escape puts it back. The chosen face gets `aria-expanded="true"`.
- [ ] **Step 3: Style it** from `.superpowers/brainstorm/1901245-1797972611/content/faces-mock.css`: `.face` 184 px (phone 150 px), `.case-row` 304 px (phone 256 px), `.face[aria-expanded="true"]` lifted `translateY(-10px)` with `box-shadow: 0 0 0 2px var(--brass)`, `.pulled.is-out` 250 px wide (phone 200 px), title in Literata 17 px. Keep `.divider` and case signs; reduced-motion users get no slide.
- [ ] **Step 4: Run** `node --test tests/js/*.test.mjs`, the grep guard, and `bash test.sh -q` — Expected: all pass, grep finds nothing.
- [ ] **Step 5: Browser check** on a throwaway server (port 4610 pattern, books copied to the scratchpad): at 1280×900 and 390×844, open `#/stacks`; covers measure 184/150 px; clicking a cover shows the panel with the title, Read and About, and no second cover image; clicking again closes it; Escape closes it; Tab to a cover + Enter opens it; a coverless book shows its drawn cover and opens too; no console errors. Screenshot both widths.
- [ ] **Step 6: Commit** — `Stacks: bigger covers, details slide out beside them`.
