# The inbox: drop a batch of books in, Loft files them

## Why

The owner gets books in large batches (torrents of about 1,000 files), not one at a time. Many of the
files are named by a 32-character hash ("9232114fcf5d3f3465bc97ca214596f0.cbr"), so neither Loft nor
other apps can tell what they are. Another session, and a hand-run `organize.py`, renamed and sorted
some of them by previewing each one. That doesn't scale.

The owner wants Loft to do what Plex does for films: work out what each file is, fill in its details,
and file it with a sensible name, so that it makes sense in Loft and in the folders on disk, and to show
only the ones it couldn't work out.

### What the owner's batches look like (four folders on this PC, read only)

| Folder | Files | Names |
|---|---|---|
| `Shows/Shows/519000` | 763 comics (CBZ, CBR) | real names ("Uncanny X-Men 142 (2).cbz") |
| `798000` | 1,000 comics | hashes; 217 sorted by hand into folders named after the issue ("Tom Strong 16/7919….cbz") |
| `1168000` | 981 comics, 9 PDFs, 2 .zip, 1 .rar | hashes |
| `2774000` | 981 ebooks (EPUB, AZW3, MOBI, PDF) | 309 hashes, the rest real names |

- In samples of 40, every hash-named file had the right extension.
- **Ebooks:** every one sampled carries its title and author inside it, and about half carry an ISBN.
- **Comics:** none sampled had `ComicInfo.xml`. Most name themselves inside the archive, through the
  top folder or the page names ("Valor 003 (EC - Aug 1955) (no ibc) (Ontology)", "Valiant 435",
  "UXM 250 (Large)"). About one in six has only pages named "001", "0001" and so on.
- There are copies: "(2)"/"(3)" files, and the same book as both MOBI and AZW3.
- The folders also hold non-books (`organize.py`, `preview.py`, a .txt, a .bak).

Loft's server runs on the owner's Windows PC (192.168.0.64). These folders are on the owner's Linux PC.
The owner copies a batch into an inbox the server can reach.

## Goals

1. An **Inbox** folder, chosen in Library settings. Loft goes through it after each scan, and when an
   admin presses **Check the inbox now**.
2. For each file, Loft works out what it is and files the ones it's sure of into the library, under a
   tidy name with the right extension. They're in the library at once and get their details filled.
3. Copies aren't added twice.
4. An **Inbox** page lists what Loft couldn't file: files it isn't sure of (you identify them), copies,
   non-books, and kinds Loft can't open. Identifying a file there files it.
5. Thousands of files in one go, at the online sources' pace, without the owner watching.

## Non-goals

- Renaming or moving files already in the books folders. Loft still never touches those; only files
  put in the inbox are moved.
- New online sources. Identification uses what Loft already asks: Comic Vine, Metron, Hardcover,
  Google Books, ISBNdb, Open Library, AniList, and the files themselves.
- Recognising a comic from its cover image.
- Opening DjVu or other kinds Loft can't read yet. They're listed as "Loft can't open this kind yet".
- Unpacking archives of books (a .zip holding EPUBs). Listed as "not a book".

## Anti-goals (failure even if it works)

- **A file filed under the wrong name.** Better left in the inbox for the owner than filed wrongly.
- **A file lost.** Nothing is deleted except by the owner, on the Inbox page, after confirming. A move
  that fails half-way leaves the original in the inbox.
- **The library flooded with copies.**
- **Hammering Comic Vine or Metron.** Their limits hold, so a big batch of comics takes hours. That's fine,
  as long as the Inbox page says so.

## Approaches considered

1. **An inbox folder (chosen by the owner).** Batches go into one folder, Loft files what it's sure
   of, and the rest wait on an Inbox page. It handles thousands, the owner deals only with the leftovers,
   and the library's own files are never touched.
2. **Tidy a books folder in place.** No copying, but it breaks Loft's rule of never touching files in
   the books folders, and a wrong match renames the owner's file.
3. **Bulk upload through Add books.** It's the same screen, but 64 GB through a browser is slow and
   fragile.

## How it works

### 1. The inbox folder

- **Library settings, under the books folders:** "Inbox: a folder for batches of books. Loft files what
  it can work out into the folder uploads go into, and lists the rest on the Inbox page." Empty means
  off (the default).
- It must exist, be readable and writable by the server, and be neither a books folder nor inside one
  (or the scan would add its files as they are). Loft says so plainly if not.
- Loft walks it recursively, skipping its own `Copies` folder (§5) and hidden files.
- A file still being copied in isn't touched: its size and modified time must be unchanged since the
  previous look, at least a minute apart. So a file is filed on the second pass that sees it.

### 2. What kind of file

- **The extension and the first bytes decide together.** ZIP is `PK`, RAR is `Rar!`, 7z is `7z`, PDF is
  `%PDF`, EPUB is a ZIP holding `mimetype` = `application/epub+zip`, MOBI/AZW3 has `BOOKMOBI` at offset
  60, FB2 is XML with `<FictionBook`.
- A ZIP or RAR of images is a comic (CBZ or CBR) whatever it's called, so the .zip and .rar in `1168000`
  are tried as comics.
- When the content says another kind than the extension, **the content wins**, and the filed copy gets
  the right extension.
- Files with no extension are identified the same way.
- TXT only when the library allows TXT, as now. Anything else is listed as **Not a book**, or as **Loft
  can't open this kind yet** when it's a known book kind (DjVu, LIT, CHM).

### 3. What book it is

Each source of a name is tried in this order. The first that is sure wins.

**Books** (EPUB, PDF, MOBI, AZW, AZW3, FB2, TXT):

1. **The details inside the file** (Loft's existing `read_file_meta`): a title and at least one author,
   neither a hash nor junk ("Unknown", "calibre", the file name itself). That's sure enough to file.
   Lookups then fill in what's missing through autofill, as for any new book.
2. Otherwise, **a lookup** by the ISBN inside the file, then by the file's own name or its folder's name
   (§3c).
   - **An ISBN match alone isn't sure.** Files carry other books' ISBNs: the owner's *Fabumouse School
     Adventure* carried a colouring book's. An ISBN match also needs one thing to agree: the author
     inside the file, or a word-for-word title match with a name from §3c (autofill's `is_sure`
     against that name).
   - A match by name uses autofill's `is_sure` against that name.
3. Otherwise it **needs the owner**.

**Comics** (CBZ, CBR, CB7):

1. **`ComicInfo.xml`** with a series and a number, or a title.
2. **Names** (§3c), parsed with Loft's existing comic name patterns (`comicmeta`) into series, number,
   year, month, publisher and volume.
3. **Sure when** either:
   - a configured comic database returns an issue that autofill's `comic_sure` accepts for those hints
     (the stricter rule from the final review: a title that is only the series name needs the number or
     month to agree); or
   - **the name alone gives a series, a number and a year.** For example, "Valor 003 (EC - Aug 1955)"
     gives Valor, #3, 1955, EC. Filing doesn't wait for a database; autofill fills in the details
     afterwards. This applies to every name source in §3c.
   - **The name patterns go beyond today's `comicmeta`:**
     - a year may come from any bracketed group holding a four-digit year from 1900 to the next year,
       alone or in a date or a publisher-and-month group ("(EC - Aug 1955)", "[1963-10-05]", "(2011)");
     - a bracketed small number like "(2)" or "(3)" is a copy marker, never a year or an issue number;
     - scan tags ("(Digital)", "(Shadowcat-Empire)", "(no ibc)", "[TUBCBG]") are dropped;
     - "#08", "08" and "008" are the same number.
4. Otherwise it **needs the owner**. For example, "UXM 250 (Large)" has no year, and "001" has no name.

**§3c Names, in order:**
- the file's own name, unless it's a hash (32 hex characters) or only digits;
- for comics, the archive's single top folder; otherwise the name the page files share, with page
  numbers and scan tags stripped ("Valiant 053 [1963-10-05] [TUBCBG]" gives "Valiant 053", dated
  1963-10);
- the name of the folder the file sits in inside the inbox, unless that's the inbox itself, a hash, or
  only digits. This is what the owner's 217 hand-sorted folders already say.

### 4. Filing

- **Into the folder uploads go into** (Library settings), as uploads are:
  - **Books:** `Author/Title/Title.ext`, using the existing `_destination` and `safe_name`.
  - **Comics:** `Series/Series #003.ext`, with the number zero-padded to 3 digits (decimals kept: #12.5),
    and `Series v2/…` when the name gives a volume. A comic with a title but no number goes to
    `Series/Title.ext`.
- **When the name is taken:** " (2)", " (3)", as uploads do.
- **The file is moved:** renamed when on the same drive; otherwise copied, size checked, then the
  original removed. If anything fails, the original stays in the inbox and the file is listed with the
  reason.
- **It's added to the library at once** (`_write_book` / `_upsert_file`, as uploads do), with the details
  Loft found. Unlike uploads, those details **aren't locked**, since no one reviewed them, so autofill can
  fill what's missing. The book joins autofill's queue as a new book.
- The cover is the file's own (the first page for comics), as for any scanned book.

### 5. Copies

- **Same bytes** as a file already in the library, or as another file in this pass: moved to
  `Inbox/Copies/` (never deleted) and listed under **Copies**, naming the book it copies. The first file
  of a pass wins.
- **Same book, different bytes** (same title and authors as a book already in the library, in any
  format; or the same comic series, volume and number): not filed. It's listed under **Already in the
  library?** with **Add as another file of that book** and **Move to Copies**.
  - **Add as another file** moves it into that book's folder (named like the book's file, with its own
    extension, " (2)" if taken) and attaches it to the existing book, which Loft already allows (a book
    can have several files). No second book is made.
- "(2)"/"(3)" in a name doesn't count by itself; only the two checks above decide.

### 6. The Inbox page

Admins only. It's reached from Library settings next to Activity, and from the notification after a pass.

```
Inbox                                         [Check the inbox now]
D:\Loft inbox · 3,712 files seen

Filed 2,904 · Waiting for Comic Vine 412 · Need you 287 · Copies 61 · Not books 48
Comic Vine allows about 40 comics an hour; the rest wait their turn.

Need you (287)
┌──────┐ 4c8a5613c0….cbr                    Pages only say "0001"
│cover │ [ Series      ] [ # ] [ Year ]  or  [Look up details]
└──────┘ [File it]   [Delete…]
┌──────┐ a2bc68bbcc….cbz                    Inside: "UXM 250 (Large)"
│cover │ [ Uncanny X-Men ] [250] [    ]      [Look up details]
└──────┘ [File it]   [Delete…]

Already in the library? (14)   Copies (61)   Not books (48)   Can't open yet (9)
```

- **Need you:** each file with its cover (the embedded cover, or the first page), its name, and why
  Loft wasn't sure. The fields are filled with Loft's best guess.
  - **Books** get title and author fields; **comics** get series, number and year.
  - **Look up details** opens the same match list as the edit form. Picking a match fills the shown
    fields and keeps the match's other details (description, publisher, date, tags, cover, credit), which
    are filed with it, as picking a match does in the edit form.
  - **File it** files the book with what's in the fields. **Only the fields the owner saw are locked**
    (title and authors; or series, number and year), so autofill can still fill in the rest when no
    match was picked.
- **Delete…** removes the file from the disk after a confirmation that names it. It's the only way Loft
  deletes anything here, and it works only on files in the inbox.
- Lists longer than 50 come in pages.

### 7. Pace, progress and records

- One pass at a time, in the background, after each scan or when **Check the inbox now** is pressed.
- **The inbox comes first** for Comic Vine and Metron: while files wait in the inbox for a database,
  autofill leaves comics alone. A match the inbox finds is applied in full when the file is filed, so
  autofill doesn't ask about the same issue again.
- **Books and comics filed from their own names are quick.** Only those needing a lookup wait on the
  sources' limits (Comic Vine: about 40 comics an hour, from the limit kept in the final review). A
  comic waiting because a database is resting is shown as **Waiting for Comic Vine** (or Metron), not
  as Need you.
- **The Activity log** gets one entry per pass ("filed 412 books from the inbox"), plus one per file the
  owner files or deletes by hand.
- **A notification** goes to admins when a pass ends with files that need them.

## Constraints

- Python and FastAPI on the server, SQLite, a vanilla-JS web app with no build step, the existing look.
- It works on Windows (the owner's server), Linux and Docker. In Docker the inbox is a mounted folder,
  and the docs say so.
- Loft never renames, moves or deletes files in the books folders. Only inbox files are moved, and only
  into the upload folder.
- The online sources' existing limits and the online-lookups switch apply. With lookups off, only the
  files' own names and details are used.

## Calls I made (the owner can change them)

1. **The name alone files a comic** when it gives a series, a number and a year, without waiting for a
   database. Cost if wrong: an odd scene name could be filed under a slightly wrong series name (still
   with the right issue).
2. **A book's own title and author file it.** Cost if wrong: a file with misleading details inside is
   filed under them. Autofill and the edit form can still fix the details, but not the file's name.
3. **The comic folder is `Series/Series #003.ext`**, without a year, so one series stays in one folder.
   Cost if wrong: two series with the same name and different years share a folder.
4. **Filed details aren't locked,** so autofill fills the gaps. What the owner files from the Inbox page
   is locked.
5. **Same book in another format isn't filed automatically;** it waits under "Already in the library?".
6. **Delete exists on the Inbox page,** with a confirmation, for inbox files only.
7. **An ISBN match needs the author or the title to agree,** because files carry other books' ISBNs.
   Cost if wrong: some hash-named ebooks with junk titles wait for the owner instead of being filed.
8. **Only what the owner saw is locked** when filing from the Inbox page.
9. **"Add anyway" attaches the file to the existing book** instead of making a second book.
10. **The inbox has first call on Comic Vine and Metron,** ahead of autofill.
11. **Years come from any bracketed group; "(2)" is a copy marker.** Cost if wrong: an odd name could be
    filed under the wrong year's issue number, though the series and number are still the file's own.
12. **Two passes before filing** (the file mustn't change between looks), so a batch still copying isn't
   half-filed.

## Left to the builder

- How the inbox's state is kept: a table keyed by inbox path plus size and modified time, with the
  state (`waiting`, `need`, `copy`, `same`, `notbook`, `cantopen`, `filed`) and the reason.
- How the "shared page name" is worked out.
- How the Inbox page pages through long lists.
- Whether a pass works through files oldest-first or name order (oldest first preferred).
- Spotting copies: by size first, then a hash of only the files whose size matches.
- Filed files take the new name (`Title.ext`), not the original stem. `_destination` keeps the original
  stem today, which would keep the hash.
