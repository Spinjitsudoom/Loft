# Folder picker Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** browse the server's folders to choose a books folder, the inbox or the backup folder.

**Architecture:** one admin-only listing request (`GET /api/folders`) in a small `folders.py`, and one
dialog module (`folderpick.js`) that the three Library settings forms open from a Browse… button; the
chosen path is put in the form's box and the form is submitted as today.

**Tech Stack:** Python/FastAPI, vanilla JS `<dialog>`, node:test.

**Spec:** `docs/superpowers/specs/2026-12-25-folder-picker-design.md`

## Global Constraints
- Admins only (403 for members). Folder names only, never files; hidden folders (leading ".", and on
  Windows the hidden/system attribute) left out; sorted case-insensitively.
- Copy: "Choose a folder", "Choose this folder", "Cancel", "This folder is already in your library.",
  "Loft can’t open this folder.", button "Browse…".

## Review Focus
1. A path that doesn't exist, is a file, or can't be read: a plain message, never a 500. (`test_folders_bad_paths`)
2. The root of a drive or "/": no parent, back button disabled. (`test_folders_root_has_no_parent`)
3. Odd names (spaces, non-ASCII, "#"): listed and openable. (`test_folders_odd_names`)
4. Members can't list folders. (`test_folders_admins_only`)
5. A relative path or "~": refused plainly (the server's folder rules want full paths). (`test_folders_bad_paths`)

---

### Task 1: The listing

**Files:** Create `src/loft/folders.py`; Modify `src/loft/app.py`; Test `tests/test_folders.py`

**Interfaces:** Produces `listing(cfg, path: str = "") -> {"path", "parent" (str|None), "folders": [names],
"places": [{"label","path"}], "books": [books folders]}`; `places(cfg) -> list`; route
`GET /api/folders?path=` (admin_user); ValueError → 400.

- [ ] Tests: `test_folders_list_names_only` (files and ".hidden" left out, sorted case-insensitively),
  `test_folders_root_has_no_parent`, `test_folders_bad_paths` (missing, a file, relative, "~" → 400 with a
  message), `test_folders_odd_names`, `test_folders_places_include_home_and_books`, `test_folders_admins_only`.
  An empty path lists the home folder.
- [ ] Run → FAIL. Implement. Run → PASS. Commit "Folders: list the server's folders for admins".

### Task 2: The picker

**Files:** Create `src/loft/web/js/folderpick.js`, `tests/js/folderpick.test.mjs`; Modify
`src/loft/web/js/admin.js`, `src/loft/web/js/backups.js`, `src/loft/web/style.css`

**Interfaces:** `pickFolder({ start, already = [] }) -> Promise<string|null>`; `wireBrowse(form, { already })`
adds a "Browse…" button that opens the picker at the box's path and, on Choose, fills `form.path` and
calls `form.requestSubmit()`. Pure, for node: `alreadyNote(path, already) -> string` (case-insensitive on
Windows-style paths, ignores a trailing slash).

- [ ] Tests: `alreadyNote` matches "G:\Books" against "g:\books\"; "" for others.
- [ ] Implement; browser check on a throwaway server (4610): open, go into a folder, back, type a
  path + Enter, Choose fills and saves; desktop and phone; no console errors.
- [ ] Version 0.2.2rc10 (desktop 0.2.2-rc10), What's new, CHANGELOG. Commit "Library settings: browse
  for folders".
