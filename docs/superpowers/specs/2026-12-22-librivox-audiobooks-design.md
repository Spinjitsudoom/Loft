# LibriVox audiobooks: design

## Why

The owner wants audiobooks in Loft, sourced and streamed directly from LibriVox (free,
public-domain recordings, the audio hosted on archive.org). Anyone signed in should be able to
search LibriVox inside Loft and press play straight away, without an admin adding anything and
without the files ever being stored on the server.

## Goals

- A **Listen** page where anyone signed in searches LibriVox and plays a book at once.
- A player that stays at the bottom of the screen while you move around Loft: play and pause,
  back 15 s and forward 30 s, speed, sleep timer, chapters, lock-screen and headset controls.
- Your place in each audiobook is saved on the server and follows you between devices.
- What you start becomes yours: on your shelves as Reading, in your library card, with your place.
- Audiobooks get what books already have: statuses, ratings, discussions, checking out, the
  Activity log.

## Non-goals

- Downloading audiobooks, or listening with no connection.
- Audio files in the books folders (local MP3/M4B). Possible later; not this round.
- A copy of LibriVox's whole catalogue (approach 2 below). Possible later.
- Read & Listen with the matching ebook, and following the text as it's read.
- Any site other than LibriVox.

## Anti-goals

- A LibriVox book appearing in everyone's library because one person played it. The library
  (stacks, covers, series, authors, search, home rows that aren't yours) stays what the admin keeps.
- Loft storing or passing through the audio: it plays from archive.org.
- Searches that hang Loft when LibriVox is slow or down.

## Decided with the owner

- Source: LibriVox, streamed directly (archive.org serves the MP3s, with seeking).
- Who: anyone signed in browses and plays (option 2), not an admin-curated list.
- How search works: live, through the Loft server (approach 1).

## What building the mockup showed (2026-12-22)

LibriVox's own API can't do an ordinary search. Its `title` only matches a whole title without its
leading article (`secret garden` finds it, `the secret garden` and `garden` find nothing) or the
start of one (`^garden`), and `author` only an exact surname. It also refuses requests with
Python's default user agent. So the search itself goes to **archive.org**, where LibriVox keeps
every recording: `advancedsearch.php` over the `librivoxaudio` collection matches words anywhere in
titles and authors and can sort by how often a recording is listened to (66 results for
"garden", the best-known first). `archive.org/metadata/<item>` gives each chapter's title, length
and MP3 and the cover image. LibriVox's API is still asked once, when a book is first kept, for its
summary and readers (matched on title and the archive.org item), with Loft's own user agent.
The same book often has several recordings (*The Secret Garden* has four): results show who
reads each one.

## Approaches considered

1. **Live search through Loft (chosen).** Each search on the Listen page goes to LibriVox's API
   from the Loft server. The browser can't ask LibriVox itself: its API sends no CORS headers.
   Books someone opens are kept in Loft's database, so their pages, places and shelves don't
   depend on LibriVox afterwards. Least to build and maintain; search takes as long as LibriVox
   (a second or two); browsing is limited to what LibriVox's search does.
2. **A copy of LibriVox's catalogue** (~20,000 books, ~50 MB, refreshed nightly). Instant search
   and browsing by genre, language or length, even while LibriVox is slow; a catalogue to keep
   in step. Can be added later behind the same page.
3. **The browser asking LibriVox directly.** Not possible (no CORS).

## Calls made by Claude (the owner may correct these)

- **Shared book, personal shelf.** The first time anyone opens a LibriVox book, Loft keeps it as
  a book (`source = "librivox"`). Everyone who starts it shares that one book, so ratings and
  discussions are shared as with ebooks. It shows only in the places that are each person's own
  (their shelves, statuses, library card, "Continue", the Listen page's "Your audiobooks"), never in
  library-wide lists.
- **Listening is reading.** Starting playback sets the status to Reading and checks the book out
  (as opening an ebook does). Reaching the end of the last chapter marks it Finished and returns
  it. Left for 30 days, it becomes Abandoned and is returned, as books do. The Activity log notes
  "started listening to …" and the return.
- **The online-lookups switch** (Library settings) covers LibriVox: when it's off, the Listen page
  and its routes are gone.
- **Covers** are fetched once from archive.org when a book is first kept, and stored like every
  other cover (so the spine colours work too).
- **"Continue"** on the home page includes audiobooks you're listening to, with a headphones mark
  and the time left.

## What the person sees

Listen page (`#/listen`, in the top bar for everyone when lookups are on):

```
 Listen                                         [ Search LibriVox…        ]
 Your audiobooks
   [cover] The Secret Garden      3 h 12 left
   [cover] Treasure Island        Finished
 Results for "garden"
   [cover] The Secret Garden · Frances Hodgson Burnett · 9 h 08 · English   [Play]
   [cover] The Garden Party · Katherine Mansfield · 4 h 51 · English        [Play]
 Audio plays from LibriVox's recordings on archive.org.
```

The player, fixed along the bottom of every screen once something has played:

```
 [cover] The Secret Garden · 4. The Cry in the Corridor     ⟲15  ▶  30⟳   1.25×   ☾   ≡
         ━━━━━━━━━━━━━●━━━━━━━━━━━━  12:40 / 21:05
```

≡ opens the chapter list; ☾ the sleep timer (15, 30, 60 min, end of chapter); the speed button
cycles 0.75, 1, 1.25, 1.5, 1.75, 2. On a phone it's two rows. The book's page shows **Listen**
(or **Resume 4. The Cry in the Corridor**) where ebooks show **Read**, plus the chapter list
with readers' names.

## Data (SQLite, additive migration)

- `books`: `source TEXT NOT NULL DEFAULT ''` and `source_id TEXT`; a unique index on
  `(source, source_id)` where `source != ''`. LibriVox books have `source = 'librivox'`, the
  LibriVox project id, no `book_files`.
- `audio_tracks`: `book_id` (cascade), `number`, `title`, `seconds`, `url` (archive.org),
  `readers` (JSON list of names). Primary key `(book_id, number)`.
- `listening`: `user_id`, `book_id` (both cascade), `track`, `seconds` (place within the track),
  `speed`, `updated_at`. Primary key `(user_id, book_id)`.
- LibriVox search results are cached a day (in `meta` or a small table) so paging and going back
  don't ask again.

## Server

- `librivox.py`: search (archive.org's LibriVox collection, words in title or author, most
  listened first, paged), fetch one recording with its chapters, keep it (books row, tracks, the
  largest cover, LibriVox's summary and readers, cleaned with nh3). With no search, the Listen page
  shows the most listened recordings. `source_id` is the archive.org item. Timeouts of
  about 15 s; LibriVox being slow or down gives a clear message, never a hang.
- Routes (signed-in users; 404 when online lookups are off):
  - `GET /api/librivox/search?q=&page=`: results (title, authors, length, language, number of
    chapters, LibriVox id, whether it's already kept and its book id).
  - `POST /api/librivox/{id}`: keep the book (or return the kept one) and give its book id.
  - `GET /api/books/{id}`: for audiobooks also `audio`: total seconds, tracks, and your place.
  - `GET` and `PUT /api/books/{id}/listening`: your place (track, seconds, speed). A PUT also
    makes the status Reading and the loan, or Finished and the return at the end.
- Library-wide queries (home rows that aren't personal, the stacks, covers grid, series, authors,
  sections, tags, search, counts) leave out `source != ''` books through one shared condition.
  Personal ones (shelves, statuses, card, Continue) keep them.
- The scanner never removes a book because it has no files when it has a `source`, and the
  library check (damaged or missing files) leaves such books out. They can't be merged with an
  ebook, and their page has no Download or Read.
- Removing an audiobook stays an admin action, as for books.

## Web app (no build step)

- `js/listen.js` (the Listen page) and `js/player.js` (the bar), with their CSS in `style.css`.
- The bar lives outside `#app` in `index.html`, so the router, which redraws `#app` on every
  screen, leaves it playing. It saves your place every 15 s, on pause, on changing chapter and when
  the page is hidden (`fetch` with `keepalive`).
- Media Session: title, author, chapter and cover; play, pause, seek back and forward, previous and
  next chapter, seek to.
- One `<audio>` element, its `src` the track's archive.org address. The next chapter starts by
  itself. The service worker leaves cross-origin requests alone, so audio is never cached.
- With no connection, Listen and the bar say it needs a connection.

## Clients

- **Desktop app:** check that nothing in the Electron shell blocks media from archive.org.
- **Loft Lite:** check on a real device that playback continues with the screen off and the app in
  the background (the emulator on the owner's PC doesn't run). If Android stops it, Loft Lite needs
  a small media playback service. Installing on the owner's Nexus 10 needs their OK first.

## Left to the builder

The exact LibriVox query parameters and how title and author results are merged; how the shared
"library-wide" condition is put in place (a SQL view, a helper, or a condition in each query) as
long as every library-wide list is covered by a test; the player's exact layout and breakpoints
within the sketch above; how the end of a book is detected (the last chapter's last seconds).
