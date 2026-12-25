# Upload to the inbox — design (small change)

**Why:** the owner's LibGen batches sit on one PC while Loft runs on another (the Windows server).
Getting a batch into the inbox meant copying across the network by hand. Add books doesn't suit
batches: it opens a details form per file, and it refuses files whose names don't say what they are,
which is exactly what the inbox works out from the contents.

**Goal:** an admin sends files or whole folders into the inbox from the Inbox page; the inbox then
sorts them as usual.

**Approaches**
1. **An upload area on the Inbox page (chosen):** any file, folders keep their layout, one file at a
   time with progress, then the inbox starts sorting. Reuses everything the inbox already does.
2. A "send to the inbox" switch on Add books: one upload screen, but Add books is built around one
   form per file and an extension check, both wrong for batches.
3. Upload a zip and unpack it on the server: one request, but a 20 GB zip has to be made first, and a
   failure loses the lot.

**Design (approved by the owner)**
- **Where:** an "Upload to the inbox" area at the top of the Inbox page, admins only. Drop files or
  folders on it, or choose files, or choose a folder.
- **Any file:** no extension check; the inbox sorts them out. Hidden files and folders (names
  starting with ".") are left out, as the inbox ignores them anyway.
- **Folders keep their layout** inside the inbox (`1168000/abc.cbz` lands as `<inbox>/1168000/abc.cbz`),
  so folder names still help the inbox.
- **One file at a time,** each with its progress and a total ("312 of 1,000 sent, 4.2 of 20 GB").
  Failed files are listed with a reason, and "Try again" resends them. Stop ends after the current file.
  Leaving the Inbox page keeps it going (the app doesn't reload); closing the tab stops it, and the
  files already sent stay. The browser warns before closing while files are being sent.
- **When a batch is done** the inbox starts sorting straight away (as "Check the inbox now").
- **No inbox folder set:** the page already says so, with a link to Library settings; no upload area.
- **The inbox's usual rules apply:** a file is written under a hidden name and renamed only when
  complete, so the inbox never sees half a file; exact copies still go to `Copies`.
- **Limits:** 2 GB per file, as Add books. A file already at that place in the inbox is never
  overwritten: the new one is saved as "name (2)", and the inbox's copy check then sets it aside if
  it's the same.

**Server:** `PUT /api/inbox/upload?path=<relative path>`, admins only, streams the body.
- The path is relative. Each part must be a real name: not empty, ".", "..", or hidden. Characters
  Windows can't store (`<>:"|?*` and control characters) become "_". Folders are created as needed.
- Errors are plain 400s: no inbox folder, a bad path, an empty file. Too big gives 413. A full drive
  says the inbox's drive is full.

**Left to the builder:** the page's exact markup; how folders dropped on the page are read (the
browser's file-system entries, read in full); the progress wording.

**Non-goals:** members uploading to the inbox (their books go through Add books and approval);
resuming a half-sent file; uploading zips to unpack.
