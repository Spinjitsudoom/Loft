# Upload to the inbox — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Admins send files or whole folders into the inbox from the Inbox page.

**Architecture:** A streaming `PUT /api/inbox/upload?path=` writes each file under a hidden name in
the inbox and renames it into place when complete (`src/loft/inbox.py` gains `upload_target` and
`finish_upload`). The Inbox page gains an upload area whose queue lives in its own module
(`src/loft/web/js/inboxupload.js`), so it keeps sending while the admin moves around Loft; its pure
parts (`relPath`, `skipHidden`, `progressLine`) live in `inboxview.js` for node tests.

**Tech Stack:** Python/FastAPI, vanilla JS (XHR for upload progress), pytest, node:test, Playwright.

**Spec:** docs/superpowers/specs/2026-12-25-inbox-upload-design.md

## Global Constraints

- Admins only (403 for members). Any file type; hidden files and folders (leading ".") left out.
- 2 GB per file (`uploads.MAX_UPLOAD`); empty → 400 "That file is empty"; too big → 413.
- Never overwrite: a taken name becomes "name (2)" (reuse `inbox._free`).
- A file is written as `.<name>.uploading` beside its final place and renamed when complete.
- Copy: area title "Upload to the inbox"; "or choose files" / "choose a folder"; "Stop"; "Try again";
  no inbox → 400 "Choose an inbox folder in Library settings first."; full drive → 400 "The inbox’s
  drive is full."; bad path → 400 "That file’s path can’t be used."

## Review Focus

1. A path with "..", an absolute path, a drive letter or a hidden part never writes outside the inbox
   or into a hidden place (`test_inbox_upload_refuses_bad_paths`).
2. A broken connection leaves no file and no hidden leftover (`test_inbox_upload_cut_off_leaves_nothing`).
3. Windows-unsafe characters in names are replaced, not refused (`test_inbox_upload_windows_names`).
4. Two files with the same name don't overwrite each other (`test_inbox_upload_never_overwrites`).
5. A folder dropped on the page with more than 100 entries is read in full (browser check, 150 files).

---

### Task 1: The upload route

**Files:** Modify `src/loft/inbox.py`, `src/loft/app.py`; Test `tests/test_inbox.py`

**Interfaces:** Produces `upload_target(cfg, rel: str) -> tuple[Path, Path]` (hidden temp path,
final path; ValueError with the plain message); `finish_upload(temp: Path, final: Path) -> Path`
(renames to `_free(final)`); route `PUT /api/inbox/upload?path=` → `{"path": "<relative saved path>"}`.

- [ ] Tests (each through the route with the admin `client`, an inbox folder set):
  `test_inbox_upload_saves_into_the_inbox` (`1168000/abc.cbz` lands at `<inbox>/1168000/abc.cbz`,
  bytes intact, response path matches), `test_inbox_upload_refuses_bad_paths` (`../x.epub`,
  `/etc/x`, `C:\\x`, `a/../../x`, `.hidden/x`, `a/.x`, `""` → 400, nothing written outside),
  `test_inbox_upload_windows_names` (`a:b?.epub` → `a_b_.epub`), `test_inbox_upload_never_overwrites`
  (second `x.epub` → `x (2).epub`), `test_inbox_upload_empty_and_no_inbox` (empty → 400; no inbox →
  400 with the copy), `test_inbox_upload_cut_off_leaves_nothing` (a body that raises mid-stream leaves
  no file and no `.uploading`), `test_inbox_upload_admins_only` (member → 403).
- [ ] Run → FAIL. Implement. Run → PASS. Commit "Inbox: upload files into it".

### Task 2: The upload area

**Files:** Create `src/loft/web/js/inboxupload.js`; Modify `src/loft/web/js/inbox.js`,
`src/loft/web/js/inboxview.js`, `src/loft/web/style.css`, `tests/js/inbox.test.mjs`

**Interfaces:** Consumes the Task 1 route. Pure, in `inboxview.js`: `relPath(file) -> string`
(`webkitRelativePath` or a dropped entry's path, else the name; backslashes to "/"),
`skipHidden(path) -> boolean` (true when any part starts with "."), `progressLine(sent, total, bytesSent,
bytesTotal) -> string` (e.g. "312 of 1,000 sent, 4.2 of 20 GB").

- [ ] Tests (node): `relPath` keeps a folder path and falls back to the name; `skipHidden` on
  `a/.DS_Store` and `.git/x` but not `a/b.cbz`; `progressLine(312, 1000, 4.2e9, 20e9)` →
  "312 of 1,000 sent, 4.2 of 20 GB" and `progressLine(1, 1, 5e5, 5e5)` → "1 of 1 sent, 0.5 of 0.5 MB".
- [ ] Implement: drop zone + "choose files" + "choose a folder" (`webkitdirectory`); dropped folders
  read through `webkitGetAsEntry`, calling `readEntries` until it returns nothing; one XHR at a time;
  failures listed with "Try again"; "Stop"; `beforeunload` warning while sending; `POST /inbox/check`
  when a batch ends; the page redraws its lists after the check.
- [ ] Browser check (throwaway 4610): choose a folder of 150 files with a hidden file and a subfolder;
  drop a folder; Stop and Try again; leave the page and come back while sending; desktop and phone;
  no console errors; the inbox then sorts them.
- [ ] Version 0.2.2rc11 (desktop 0.2.2-rc11), What's new, CHANGELOG, README (the inbox section).
  Commit "Inbox: upload files and folders from the Inbox page".
