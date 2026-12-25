# Folder picker — design (small change)

**Why:** typing a server path for a books folder, the inbox or backups is error-prone, especially on
Windows ("G:\Books\Comics"). The owner wants to browse the server's folders instead, like the picker
they showed from another app (used only as the idea; built in Loft's own look and code).

**Approaches considered:**
1. **One shared picker window, a Browse… button beside each path box (chosen).** One server listing
   request, one dialog module, reused by all three fields; the boxes stay for typing or pasting.
2. Replace the path boxes with the picker. Loses pasting, which owners with long paths use.
3. A picker only for books folders. The inbox and backups have the same problem.

**Design:**
- Library settings: **Browse…** beside **Add a folder**, the **Inbox folder** and **Back up to**.
- The window: shortcuts (home; the books folders already in Loft; the drives: C:\, E:\… on Windows,
  / and the usual mount folders on Linux and macOS, /books in Docker); a back button to the parent; a
  path box (type and press Enter); the list of folders inside, names only, hidden folders included
  (the owner's call: Loft can scan them);
  **Choose this folder** and **Cancel**.
- "This folder is already in your library" for the books field. For the inbox and backups, choosing
  submits the field as today, so the server's existing plain messages show (e.g. inside a books
  folder).
- Choosing fills the box and saves straight away, as the field's own button does.
- Admins only. Only folder names the server can read; a folder it can't open says so.

**Non-goals:** making new folders from the picker; showing files.

**Left to the builder:** the listing's sort (case-insensitive, by name); how many shortcuts.
