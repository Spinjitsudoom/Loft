# Changelog

## 0.2.2rc20 (2026-12-30, test build)

- **Deleting books and files you no longer want**, from a book's Edit page. Its new Files list shows
  each file with a Delete that only marks it: nothing is deleted until Save changes, and Cancel keeps
  everything. Save asks first, then deletes the marked files from the disk for good, along with any
  folder they leave empty. Deleting every file deletes the book, with its progress, ratings, shelves and
  discussion. A kept LibriVox recording has Remove from library instead, which deletes nothing from
  LibriVox. Noted in the activity log.

## 0.2.2rc19 (2026-12-29, test build)

- **Leave Calibre…** in Library settings, for a books folder that still holds a Calibre library. Each
  Calibre book keeps its details as Loft's own (scans no longer replace them) and its files move to
  where Loft files books: Author/Title/Title, or Series/Series #003 for a comic. Then Calibre's files go:
  metadata.db and its settings backup, and the metadata.opf and cover.jpg in each of its folders, with
  the folders once empty. Other files are left alone. If a file can't be moved, Calibre's library is
  kept and leaving again picks up where it stopped. Noted in the activity log.

## 0.2.2rc18 (2026-12-29, test build)

- Library check: **Delete…** now works for books from a Calibre library too. The file is removed from
  the disk; Calibre's own database isn't changed, so Calibre still lists the book, and that listing is
  set aside in the check instead of showing as a missing file.

## 0.2.2rc17 (2026-12-28, test build)

- Library check: files that won't open are tried again after an update, and whenever the program
  that unpacks RAR comics changes. CBR comics checked before Windows could open them no longer
  show as damaged.
- Library check: **Try again** and **Delete…** on each file that won't open. Delete asks first, then
  removes the file from the books folder and its book from the library; it's noted in the activity
  log.

## 0.2.2rc16 (2026-12-28, test build)

- Inbox: a comic with the same series, number and cover as one already in the library is listed as
  possibly already in the library, without asking Comic Vine or Metron. Waiting comics are checked
  again once after this update.
- Look up details says which runs Comic Vine looked in ("Uncanny X-Men Annual (2006, 1 issue)"), or
  that no run has the name.

## 0.2.2rc15 (2026-12-28, test build)

- Comic Vine: a comic named without a year ("Uncanny X-Men 215") is looked for in the run long enough
  to reach its number (the 1963 one), not just the three newest runs, so its cover can match.
- Comics the inbox left for you are decided again once after this update, and whenever the RAR tool
  changes.

## 0.2.2rc14 (2026-12-28, test build)

- CBR (RAR) comics open on Windows without installing anything: Loft uses WinRAR's or 7-Zip's tool from
  Program Files when there is one, else Windows' own tar (page names with brackets included).
- Comics without a cover get one from their file after the next scan, and again whenever the RAR tool
  changes.

## 0.2.2rc13 (2026-12-27, test build)

- Look up details: picking a match replaces the title too (a hash-named comic kept its hash).
- Cover matching: blank pages and "no picture" placeholders aren't compared; back and variant covers
  don't stand in for the front; a cover match that contradicts the comic's name isn't taken by itself;
  a search from cover text alone needs a closer cover; Look up details waits at most 3 seconds for
  pictures.
- Releases carry only the server, desktop and Android downloads, not the cover-text packs.

## 0.2.2rc12 (2026-12-25, test build)

- Comics are matched by their cover: autofill, the inbox and Look up details compare a comic's cover
  with the covers of the Comic Vine and Metron issues a search found (a 64-bit fingerprint, kept per
  picture). One matching cover settles it; a clearly different cover stops a name-only match.
- Read text on comic covers: an optional add-on (about 150 MB, downloaded from the covertext-1
  release and checked against its checksum) that reads a cover's title, number and date in a
  separate low-priority process, to search for comics with nothing else to go on.
- Look up details says when Comic Vine or Metron didn't answer.
- The standalone server builds include Python's whole standard library, for the add-on.

## 0.2.2rc11 (2026-12-25, test build)

- Upload to the inbox: an admin sends files or whole folders into the inbox from the Inbox page.
  Any kind of file; folders keep their layout; hidden files are left out; one file at a time with a
  running count, Stop, Carry on and Try again. Each file is written under a hidden name and renamed
  when complete, never overwrites, and keeps names Windows can store.
- The inbox comes back by itself a minute after a pass that left files waiting to settle, so new
  files no longer wait for the next scan.

## 0.2.2rc10 (2026-12-25, test build)

- Library settings: a Browse… button beside Add a folder, the inbox folder and Back up to opens a folder
  picker for the server's folders (names only, hidden folders included), with shortcuts to the home
  folder, the books folders and the drives. Choosing fills the box and saves it, so the usual checks
  still apply. Admins only.

## 0.2.2rc9 (2026-12-25, test build)

- An inbox for batches of books: choose an inbox folder in Library settings, copy a whole batch into
  it, and after each scan Loft works out what each file is (from its first bytes, the details inside
  it, the names inside comic archives, and Comic Vine or Metron) and files what it's sure of into the
  folder uploads go into, as `Author/Title/Title.ext` or `Series/Series #003.ext`, with the right
  extension. Exact copies go to the inbox's `Copies` folder; books that may already be in the library
  wait for you. Everything else is listed on the new Inbox page, where you fill in a title or series,
  look it up, file it, add it as another file of a book, set it aside, or delete it. While comics
  wait in the inbox for Comic Vine or Metron, autofill leaves comics alone. One Activity entry per
  pass, and a notification when files need you.

## 0.2.2rc8 (2026-12-24, test build)

- Comic details from Comic Vine and Metron: for comics, Look up details and autofill ask them first,
  by the issue's title, or by series and number when Loft knows them. Library settings take a Comic
  Vine API key and a Metron username and password. Autofill takes a comic match only when the title
  and the year, number or publisher agree and exactly one issue fits. Book pages credit and link to
  the source.
- Comics' own details: ComicInfo.xml inside CBZ, CBR and CB7 files, and file names like
  `Title -- Series, Volume 2, 1962 mar -- Publisher` or `Series 004 (2016)`, fill empty details when
  the library is scanned.
- Picking a match in Look up details now replaces what the match has (authors, series and number,
  date, publisher, description, language, tags and cover); the title stays, and Save keeps it.
- A calmer home page: Continue, then "From your shelves today" (one unstarted book a day from your
  shelves, then the next in a series you've read from, then anything; Another pick cycles) beside
  the five newest books, then tiles for your shelves, series (up to 6) and genres (up to 6, skipping
  General, Fiction, Nonfiction and Media Tie-In).
- An Overview at the top of Library settings, for admins: books, authors, series, people, time read,
  size on disk, a sentence about the week and 14 days of reading (brass) and listening (teal) bars.
  Time is recorded from the gaps between place saves, at most 5 minutes (reading) or 1 minute
  (listening) per save.
- Audiobooks from LibriVox: a Listen page (for everyone, while online lookups are on) searches
  LibriVox's recordings on archive.org; Play keeps the recording in Loft as an audiobook and plays
  it from archive.org (nothing is stored on the server). A player bar along the bottom keeps
  playing across Loft: chapters, back 15 s and forward 30 s, speed, sleep timer, Media Session.
- Your place in an audiobook is saved on the server as reading progress, so listening checks the
  book out, shows in Continue and finishes and returns it like reading does. Audiobooks stay out
  of the library's own lists (stacks, search, home rows, the check, autofill) and scans never
  remove them.
- The stacks show covers only, 184 px wide (150 px on a phone); clicking one slides its details
  out beside it. The spines, the Spines/Covers switch and the spine colouring job are gone.
- Books with no cover get one from Open Library after each scan: by the ISBN inside the book's
  file, else a title match Loft is sure of. Never replaces a cover or an admin's choice; a book
  not found is asked about again after 30 days.

## 0.2.1 (2026-12-22)

- Updates look after themselves. Everything checks every 6 hours. The server installs a downloaded
  update by itself between 2 and 6 at night once nobody has used Loft for 30 minutes (any quiet
  half hour after three days); **Install updates by themselves** in Library settings turns it off.
  A git checkout pulls with **Update** (never by itself, never with local changes).
- The desktop app installs updates when it's closed on Windows and Linux (AppImage, .deb), with a
  notification to restart sooner; on a Mac it downloads the new .dmg and opens it.
- Loft Lite checks in a background job and offers an update with a notification, once it has
  checked the file is Loft Lite, the release's version and newer. Its version code now follows
  the version (0.2.1 is 201).
- Releasing: a `v*` tag builds every download, Loft Lite signed by the workflow, and publishes
  the release only when all of them built. Test builds (`0.2.1-test1`) count as older than their
  release.
- `install.sh` installs the Linux server with one command (`curl … | bash`): a systemd service
  that starts with the computer (a user service without sudo), checked against SHA256SUMS,
  `--uninstall` to remove it. It refuses clearly on ARM, old systems (glibc before 2.35) and a
  busy port.
- The Docker instructions work on a fresh Ubuntu server: Docker from get.docker.com, the compose
  file saved as `compose.yaml`, and what goes wrong with Ubuntu's `docker.io` and the Docker snap.
- Fixed: a lookup for a book whose file carries another book's ISBN now also searches by title.

## 0.2.0 (2026-11-24)

- The stacks: every spine looks bound (cloth, raised ribs, a title label) in two colours picked
  from its own cover, and the whole title fits, smaller or on two or three lines. Existing books
  get their colours in the background after updating.
- Checking out: opening a book checks it out to you; finishing it, leaving it for 30 days, or
  Return on its page returns it. It never locks a book: others can still read it, and its page
  says who has it out. Your library card (`#/card`, from Your settings) lists your loans.
- Ratings: one to five stars per person on a book's page, or when you reach its end; everyone
  sees the average. Book lists can be sorted, Highest rated among the choices.
- Go to a page: tap "Page x of y" in the reader (or press G) and type a page.
- Activity (`#/activity`, admins): sign-ins, people, books added, edited and removed, loans,
  ratings, requests, comments and Loft's own work (scans, backups, updates), kept for a year.
- Open Library matches fill in the publisher and language from the edition that matches the search;
  before, a work with several editions (most books) left them empty.
- Hardcover matches bring a publisher and language too, from the book's default ebook edition (else
  its print one).
- Fixed: long one-word titles pushed pages wider than a phone; Kindle books took their title from
  the file name; a new library's first scan could fail with "database is locked"; the Windows
  tray's Restart could start two servers; an empty library's stacks offered Clear filters.

## 0.1.8 (2026-11-23)

- Windows: Restart to update (and Update in the tray's menu) installs the new version and starts
  Loft Server again; before, a copy installed with the setup closed and stayed closed, still on the
  old version. Loft now starts the setup and keeps running; the setup closes Loft, installs over it
  and starts it again, and writes what it did to `%LOCALAPPDATA%\Loft\update-setup.log`. If the
  setup can't start, Loft stays running as it was.
- What an installed update leaves beside Loft is cleared when it next starts, and a download cut
  short (Loft closed in the middle of it) no longer shows as "downloading" in Library settings.
- Loft's last log lines before it restarts into a new version are no longer lost.

## 0.1.7 (2026-11-23)

- Reading status for every book: Want to read, Not started, Reading, Incomplete (after 15 days
  unread), Abandoned (after 30), Finished; set any by hand from the book's page. Continue reading shows
  only what you're reading; a new Incomplete row on home; the stacks filter by every status.
- Search finds books from the words you remember: in any order, with typos, without apostrophes or
  hyphens, and from the description too; the best matches first.
- Picture books get the Pages settings on their edit page: reading direction (starting at the book's
  own), page order (move, hide, blank pages), splitting pages that hold two printed pages, and the
  wraparound cover. A setting change doesn't download a book again, and your place and bookmarks stay
  on their pages.
- Docker: the image is published as `ghcr.io/spinjitsudoom/loft` (amd64 and arm64) with every
  release, and `compose.yaml` uses it. It makes `/data` Loft's when it starts, then runs Loft as
  `PUID`:`PGID` (1000). Each release has `loft-compose.yaml`, and `loft-zimaos.yaml` to install
  Loft on ZimaOS or CasaOS as a custom app.

## 0.1.6 (2026-11-22)

- Fixed-layout books (picture books, many children's books; EPUB, or Kindle AZW3) are read as pages,
  each exactly as the book designed it: its pictures, fonts and words where they belong, scaled to
  the screen, with the page curl, spreads, Scroll mode, zoom, bookmarks and offline downloads. Such
  as Geronimo Stilton's *Wedding Crashers*, which showed as stray lines of text on empty pages.
- Fonts stored scrambled in EPUBs (the standard font obfuscation, not DRM) are unscrambled.

## 0.1.5 (2026-11-21)

- Backups: Loft backs up its library by itself (Library settings, Backups): the database, covers
  chosen by hand and books waiting for approval, in one zip. Every day, every week or off; to a
  folder of the admin's choosing; keeping a week of dailies then eight weeklies, or the newest 5,
  10 or 30. Back up now, Download and Restore (which backs up what's there first). Admins are told
  when a backup can't be made.

## 0.1.4 (2026-11-21)

- On Windows, opening `loft-server.exe` directly (by double-clicking it, or from a shortcut made
  by the first 0.1.3 setup) starts Loft Server in the tray instead of a console window. Typed in
  a terminal, it still runs there.
- A Windows server installed by the first 0.1.3 setup updates itself to this one and ends up in
  the tray.
- What's new opens in Loft instead of on GitHub: a pop-up after each update (once), and from Your
  settings and Library settings any time. Before updating, Library settings shows the new
  version's notes. Each release carries them as `whatsnew.json` (from `src/loft/web/whatsnew.json`).

## 0.1.3 (2026-11-21)

- The Windows server has a setup (`loft-server-<version>-windows-x64-setup.exe`): no administrator
  needed, Start menu shortcuts, and an uninstaller that leaves the library's data alone. Installed
  copies update themselves by running the next setup. The zip is still there for anyone who'd
  rather unpack it.
- Loft Server for Windows runs in the background, with an icon in the notification area (like
  Shelf Server): Open Loft, the address other devices use, Update, Start with Windows, the data
  folder, Restart and Quit. No console window; the server's messages go to
  `%LOCALAPPDATA%\Loft\server.log`, and settings to `%LOCALAPPDATA%\Loft\config.toml`.

## 0.1.2 (2026-11-20)

- Loft keeps itself up to date: the standalone server downloads new versions and an admin chooses
  when to restart into them; the desktop app (Windows, Linux AppImage) and Loft Lite download them
  and ask; everything else is told a new version is out.
- The folder inside each server download is now just `loft-server`.

## 0.1.1 (2026-11-20)

The first release. Downloads for Windows, macOS, Linux and Android, and what's in it:
[docs/releases/0.1.1.md](docs/releases/0.1.1.md).

- Standalone server for Windows, macOS (Apple silicon) and Linux, needing nothing else installed.
- Desktop app for Windows, macOS and Linux; Loft Lite for Android.
- Previous and Next on a book's page.
- New books' missing details are filled in automatically from sure matches (and can be undone).
- Hardcover and ISBNdb as lookup sources.
- Renamed from Alcove to Loft.
