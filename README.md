# Loft

A self-hosted ebook library with pages that turn like paper. Your books stay where they are;
Loft reads them, shelves them, and lets everyone you invite read them on a phone, tablet or
computer.

**[Website and interactive demo →](https://spinjitsudoom.github.io/my-portfolio/loft.html)**

- **A library that looks like one.** A calm home page, and **the stacks**: every book face-out on
  bookcases, shelved by series, section or author. Tap a cover and its details slide out beside it.
  Check books out, rate them, and keep a library card.
- **A reader that turns like paper.** Comics and PDFs page by page, EPUB, Kindle and FB2 laid out
  to your font and size; two pages side by side on wide screens; manga right to left.
- **For several people.** Each with their own place in each book, bookmarks and shelves. Members can
  submit books (you approve them), ask for books, and talk about each one without spoilers.
- **Audiobooks.** Search LibriVox's free recordings and listen in Loft, with your place kept.
- **Details by themselves.** Covers, descriptions, series and authors from Hardcover, Google Books,
  Open Library, Comic Vine and Metron. Drop a whole batch, even files named by a string of letters
  and numbers, into an inbox folder (or upload it from the Inbox page), and Loft works out what each
  one is and files it.
- **Offline.** Download a book and read it with no connection; your place catches up later.

## Install

### Download

Each [release](https://github.com/Spinjitsudoom/Loft/releases/latest) has the server for Windows,
macOS and Linux (nothing else to install: unpack it, start `loft-server`, open
`http://localhost:4545`; on Windows there's also a setup, `loft-server-…-setup.exe`: Loft Server then
runs in the background with an icon by the clock, and starts with Windows), the desktop app for each, and Loft Lite
for Android. The release page says
what each system asks the first time.

### On a Linux server (Ubuntu 22.04, Debian 12 or newer, 64-bit PCs)

One command installs Loft, keeps it running in the background and starts it with the computer:

```bash
curl -fsSL https://raw.githubusercontent.com/Spinjitsudoom/Loft/master/install.sh | bash
```

Run it as yourself (it asks for your password once, for the background service). Then open
`http://<that computer>:4545`. Loft updates itself from then on. Run it again to repair Loft;
`bash -s -- --uninstall` instead of `bash` removes it and keeps your library data.

### With Docker (any Linux server, NAS or Raspberry Pi)

On a server without Docker yet, install it with Docker's own script (Ubuntu's `docker.io` package
has no `docker compose`, and the Docker snap can only see your home folder):

```bash
curl -fsSL https://get.docker.com | sudo sh
mkdir loft && cd loft
curl -fsSL -o compose.yaml https://github.com/Spinjitsudoom/Loft/releases/latest/download/loft-compose.yaml
nano compose.yaml        # change /path/to/your/books to your books folder
sudo docker compose up -d
```

and open `http://<that computer>:4545`. More in [docs/docker.md](docs/docker.md).

### Directly (Linux and macOS)

Loft needs [uv](https://docs.astral.sh/uv/) (it fetches the right Python itself). For CBR comics,
install `unar` (or `unrar`, `7z` or `bsdtar`).

```bash
cp config.example.toml config.toml     # set books_dirs to your books folder
bash run.sh
```

Then open `http://localhost:4545`. To keep it running and start it with the computer, see
[deploy/loft.service](deploy/loft.service).

**The first person to open a new Loft makes the admin account.** After that, the admin adds
people in **Library settings → People**, or lets them ask to join from the sign-in page.

## On Android

**Loft Lite** (`android-lite/`) is the web app in a small Android shell: it asks once for the
server's address, then opens straight onto your library. It keeps the app's own files on the phone,
so with no connection it still opens onto your downloaded books (even over plain http), keeps the
screen on while you read, lets you pick books from the phone to add or send, and saves files to
Downloads. Build it with `bash android-lite/build.sh` (needs the Android SDK and a JDK; see the
script), then install `android-lite/build/loft-lite.apk`.

## On a computer

**Loft for Windows, macOS and Linux** (`desktop/`) is the web app in its own window (Electron).
It asks once for the server's address, opens straight onto it after that, and from
the second start opens with no connection too, onto your downloaded books. **Change server** is
in its menu (Alt shows it) and in Your settings. To run it: `cd desktop && npm install &&
node node_modules/electron/install.js && npm start`; to package it: `npm run dist:linux` (or
`dist:win`, `dist:mac`). The standalone server is built with
`uv run --with pyinstaller python packaging/build_server.py`; pushing a `v*` tag builds everything.

## Updates

Every part of Loft looks for a new version every 6 hours and keeps itself up to date. Only Loft's
release page on GitHub is asked; nothing about your library is sent.
- **The standalone server** (and the Windows setup) downloads it, then installs it by itself at
  night once nobody has read for 30 minutes (after three days without such a night, any quiet
  half hour). Turn **Install updates by themselves** off in **Library settings → Loft version** to
  choose the moment with **Restart to update** instead.
- **A copy run from source** (a git checkout) is told; **Update** pulls the new code (only when the
  copy has no changes of its own) and restarts. It never updates by itself.
- **Docker** is told a new version is out: `docker compose pull && docker compose up -d`.
- **The desktop app** on Windows and Linux downloads it quietly and installs it when you close Loft
  (a notification lets you restart into it sooner). On a Mac it downloads the new .dmg to Downloads
  and opens it, for you to drag Loft into Applications.
- **Loft Lite** checks in the background and shows a notification, "Loft Lite 0.2.1 is ready. Tap
  to install."; Android asks you to confirm.

**Releasing:** run the Release workflow by hand first (`gh workflow run release.yml`): a trial that
builds everything and publishes nothing. Then push a `v*` tag matching `pyproject.toml`'s version;
the workflow builds every download, Loft Lite signed with the release key (kept in the
`ANDROID_KEYSTORE_BASE64` and `ANDROID_KEYSTORE_PASSWORD` secrets), and publishes the release once
all of them built.

## Away from home

Loft isn't meant to face the internet. Use [Tailscale](https://tailscale.com): install it on the
server and your devices, and open `http://<server's Tailscale name>:4545`. For https (which lets a
phone keep the app itself for opening offline), run `sudo tailscale serve --bg 4545` and use
`https://<server>.<tailnet>.ts.net`.

## Your books

- Formats: EPUB, PDF, CBZ / CBR / CB7 comics, Kindle (MOBI, AZW, AZW3) and FB2. Plain-text files only
  if you turn them on (a stray notes file shouldn't appear as a book). Protected (DRM) books are
  listed but can't be opened.
- Loft **never renames, moves or rewrites your files.** Details you edit are kept in Loft's own
  database and survive rescans. Books added in Loft are saved into the folder you choose, as
  `Author/Title/file`. The one exception is the inbox (below): files you put there are moved into
  that folder once Loft knows what they are.
- Comics tell Loft about themselves: the `ComicInfo.xml` inside many CBZ and CBR files, and names
  like `Valor 003 (EC - Aug 1955)` or `Pinocchio -- Four Color, Volume 2, 1962 mar -- Dell`.
- Calibre libraries are recognised: titles, authors, series and covers come from them once.
  **Leave Calibre…** (Library settings, under Books folders) makes them Loft's own: each book keeps
  its details, its files move to Author/Title/Title (Series/Series #003 for a comic), and Calibre's
  files (metadata.db, and each folder's metadata.opf and cover.jpg) are deleted.

## Finding books

- **Home**: the book you're on, then what else you're reading, **From your shelves today** (one
  book you haven't started, a new one each day) beside the newest books, and tiles for your
  shelves, series and genres.
- **Reading status**, each person's own for each book: Want to read, Not started, Reading,
  Incomplete, Abandoned or Finished. Loft keeps it up to date as you read (Incomplete after 15 days
  unread, Abandoned after 30, Finished at the last page); set any of them by hand on the book's page.
  Continue reading shows only what you're reading, and books you stopped get an Incomplete row.
- **The stacks** (the shelf icon): bookcases shelved by **Series**, **Sections** or **Authors**
  (by surname, with name cards between them), narrowed by reading status, section, author or
  format. Tap a cover and its title, author, series, **Read** and **About** slide out beside it.
  Books with no cover get one from Open Library by themselves.
- **Ratings**: give a book one to five stars on its page; lists can be sorted by **Highest rated**.
- **Sections** are the library's categories. Loft suggests them from your books' tags; arrange
  them in **Library settings → Sections** (a book stands in the first section it matches).
- **Search** finds books from the words you remember, in any order: in titles, series, authors, tags
  and descriptions, forgiving typos, apostrophes and hyphens, with the best matches first.

## Reading

- Tap the middle for controls; the edges turn pages (swap them for left hands in Your settings).
- PDFs and comics: zoom, two-page scans split into pages, wraparound covers, **Right to left
  (manga)**, and **Arrange pages** (move, hide, or add blank pages; the file is never changed),
  all on the book's edit page.
- EPUB and the others: font, size and margins in the reader's settings.
- Fixed-layout books (picture books and many children's books, EPUB or Kindle) are read as pages,
  each as the book designed it, with its pictures and fonts: the page curl, two pages side by side
  when there's room, zoom, and downloads. Their text size can't change; zoom instead. Pages are
  shown in a sealed frame: nothing in a book runs, and nothing outside it is loaded. Their edit page
  has the same page settings as comics: reading direction (starting at the book's own), **Arrange
  pages**, splitting pages that hold two printed pages (for books made from scans), and the
  wraparound cover.
- **Go to page**: tap "Page x of y" (or press G) to jump to any page.
- Your place and bookmarks follow you between devices.

## Checking out

Opening a book checks it out to you; finishing or abandoning it returns it. Anyone can still read a
book that's out: the book's page just says who has it. **Check out** and **Return** on the book's
page do it by hand. **Your library card** (in Your settings) lists what you have out and what
you've returned.

## Listening

**Listen** (the headphones) searches [LibriVox](https://librivox.org)'s free public-domain
audiobooks; press **Play** and it starts. Nothing is stored on your server: the audio comes straight
from archive.org, so listening needs a connection. The player stays along the bottom while you move
around Loft, with chapters, 15 and 30 second skips, speeds from 0.75× to 2×, a sleep timer and the
lock-screen controls. Your place is kept on the server, so you can carry on from another device.
An audiobook you start shows on your shelves, with its own ratings and discussion. The Listen page
goes away when **Online lookups** are off.

## Adding and editing books (admins)

- **+ → Add books**: drop files, check the details (from the file, and with **Look up details**),
  save. Picking a match puts all its details in the form, its title included.
- **Look up details** asks Hardcover, Google Books, ISBNdb and Open Library, and AniList for manga.
  For comics it asks **Comic Vine** and **Metron** first, by the issue's title, or by series and
  number. Each needs a free key or account, added in Library settings. Details from them are credited
  on the book's page. Matches whose cover is the comic's own come first, marked **Cover matches**,
  and the list says when Comic Vine or Metron didn't answer, and which runs Comic Vine looked in.
- **Comics are matched by their cover.** Autofill and the inbox compare a comic's cover with the
  covers of the issues a search found: one matching cover settles it, and a clearly different cover
  stops a match its name alone would have made.
- **Read text on comic covers** (Library settings, off by default) downloads an add-on of about
  150 MB that reads the title, number and date off a comic's cover, for comics with nothing else to
  search by, such as files named by a string of letters whose pages are just `001.jpg`. What a cover
  says is only a search: the cover itself still has to match.
- **Autofill** looks new books up by themselves and fills in what's missing, only from a match it's
  sure of.
- **Edit** on any book's page: details, cover, and for page books their layout. Its Files list can
  delete files you no longer want, or the whole book; nothing is deleted until you save.
- **Library check** (Library settings): books without covers, authors or tags, damaged or
  protected files, possible duplicates, gaps in series. A file that won't open can be tried again
  or deleted from the disk (Calibre's own database isn't changed, so Calibre still lists it); they're also tried
  again by themselves when Loft gets a new way to open them. For books with no tags or no cover,
  **Look them up one by one** goes through them: each is looked up (its title tidied first, and by
  title alone if the author finds nothing), you pick the match, and only what's missing is filled in.
- **Google Books** needs a free key (Library settings): it knows the editions themselves, like
  English manga volumes with their covers and ISBNs.

## The inbox (admins)

For batches of books, such as a download that brings a thousand files at once, many named by a
string of letters and numbers. Choose an **Inbox** folder in **Library settings → Books folders**
(it can't be a books folder or inside one) and copy the whole batch into it. Or send it from the
**Inbox** page: drop files or whole folders on **Upload to the inbox**, or choose them. Folders keep
their layout, files go one at a time with a running count, and hidden files are left out.

After each scan, and a minute after files arrive, Loft looks at every file that has stopped changing:
- **What kind it is**, from its first bytes, not its name, so a file with the wrong extension or none
  is filed with the right one. Damaged downloads and kinds Loft can't open yet (DjVu, LIT, CHM) are
  set aside.
- **What book it is**, from the details inside it, the names inside comic archives, its folder's
  name, and the lookup sources. Loft only files what it's sure of, into the folder uploads go into,
  as `Author/Title/Title.epub` or `Series/Series #003.cbz`.
- **Copies** of a file already in the library go to the inbox's own `Copies` folder. Loft never
  deletes them by itself.
- **Another copy of a comic you have**, with the same series and number and the same cover, is
  listed as possibly already in the library, without asking Comic Vine or Metron.

The **Inbox** page (beside Activity in Library settings) lists the rest: fill in a title or series,
**Look up details**, then **File it**; add a file to a book you already have; move it to Copies; or
delete it. Comic Vine answers about 40 comics an hour, so a big batch of comics takes a while; the
page shows how many are waiting.

## People

- **Members** see the whole library, read, keep shelves, and:
  - **submit books**: they fill in the details and an admin approves or declines (**+ → Approvals**);
  - **ask for books**: others vote, and everyone who asked is told when it's added;
  - **talk about a book** on its page or in the reader. Each message shows where its writer was;
    one from further on than you is blurred until you get there (tap to read it anyway).
- **Notifications** (the bell): replies, books you asked for arriving, and for admins, what's waiting.
- **Overview** (top of Library settings, for admins): books, authors, series, people, time spent
  reading and listening, size on disk, and two weeks of reading and listening, day by day.
- **Activity** (Library settings): who did what, for a year: sign-ins, new books, edits, loans,
  ratings and what the inbox filed.

## Downloads

**Download** on a book's page keeps it on that device to read with no connection (comics and PDFs
as page images, EPUBs and the like with their pictures). They're under **On this device** at home
and in **Your settings → Downloads**. Progress and bookmarks made offline are sent when the server
is back; a book that changes on the server downloads again by itself.

## Backups

Loft backs up its library by itself (**Library settings → Backups**): everything a rescan can't
bring back, meaning accounts, reading progress, shelves, bookmarks, edits and filled-in details,
covers chosen by hand, and books waiting for approval. Each backup is one zip
(`loft-YYYY-MM-DD-HHMMSS-<code>.zip`).

- **How often:** every day (the default), every week, or off.
- **Where:** `backups/` in Loft's data folder until you pick another folder. Another drive is
  safer. Not a books folder (Loft only reads those) and not inside Loft's data folder. Loft leaves
  a small `.loft-backups` file there; if the drive isn't connected, Loft doesn't back up anywhere
  else, and admins are told.
- **How many:** a week of daily backups then one a week for eight weeks (the default), or the
  newest 5, 10 or 30. Only files named like Loft's backups are ever removed.
- **Back up now**, **Download** and **Restore**. Restoring first backs up what's there, so it can be
  undone the same way, and everyone signs in again afterwards. If it can't finish, nothing changes.
- Several Lofts can share a backup folder: each prunes only its own (their names end in a short
  code for the Loft that made them), and any of them can be restored.

Backups hold the lookup keys saved in Library settings, but not what signs people in.

## Where things live

Loft's own data (`~/.local/share/loft`, or `/data` in Docker): `loft.db` (accounts, the
library, progress, settings), `covers/`, `pages/` (page images, pruned to `page_cache_mb`), and
`uploads/` (books waiting to be saved or approved), and `backups/` unless they go elsewhere.

## Development

```bash
bash run.sh                     # the server, on port 4545
bash test.sh -q                 # the tests
```

`run.sh` and `test.sh` keep the Python environment on local disk (`~/.local/share/loft/venv`),
since a network share can't hold one. The design and the decisions made along the way are in
`docs/superpowers/specs/`.

## Licence

AGPL-3.0-or-later. See [LICENSE](LICENSE).
