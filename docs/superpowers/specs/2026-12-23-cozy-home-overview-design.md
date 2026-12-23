# A calmer home page, and an Overview for admins

Mockups: the design canvas "Loft home and Overview mockups" (board "Home: A, with B's daily pick" and
board "Library settings: Overview").

## Why

The home page builds about 19 rows of identical covers (every series gets a row, every common tag gets
a row). It feels overwhelming rather than like a library you'd sit in. The user wants it cozy and calm.

Admins also have no at-a-glance picture of the server: how big the library is, and how much people
actually read and listen. The user liked an Overview from another app (big figures, a sentence about the
week, two weeks of bars) and wants the bars to show **reading time and listening time, in different
colours**.

## Goals

- The home page shows at most a handful of sections, each different in kind, so it can be taken in at a
  glance.
- One gentle suggestion a day of something to read from your own shelves.
- Admins see the library's size and the last two weeks of reading and listening at the top of Library
  settings.

## Non-goals

- No new recommendations engine, no ratings-based suggestions.
- No per-person reading stats for members (a later idea; this records the data that would need).
- No change to the stacks, the book page, the reader or the player.

## Anti-goals

- The home page must not lose anything people reach today: every series, genre and shelf stays one click
  away.
- Members must never see other people's reading time. The Overview is admins only.

## Approaches considered

- **A. Fewer rows, same page:** hero, Continue, Recently added, one row of series tiles, one row of
  genre tiles. Smallest change.
- **B. A reading nook:** a new top area (current book large, other books in progress beside it,
  listening card), a daily pick, series tiles, genre chips. Coziest, most work.
- **C. Tabs** (Reading / My shelves / Discover). Least overwhelming, but more clicks and less cozy.

**Picked: A, with B's "From your shelves today" pick beside a shorter Recently added.**

For the Overview's bars, counting Activity entries per day was the alternative; the user chose reading
and listening time. Time is recorded from the place saves Loft already receives (below), rather than a
new heartbeat from every open reader, so there is no extra traffic and offline reading counts when it
syncs.

## The home page, top to bottom

1. **The big book at the top**, unchanged: what you're reading or listening to, else the newest book.
2. **Continue**: your other books and audiobooks in progress, as now (audiobooks carry their headphones
   badge). Shown when you have two or more on the go, as now.
3. **From your shelves today** (left, about two fifths) beside **Recently added** (right, the 5 newest,
   "See all" opens the stacks sorted by newest). On a phone the two stack, pick first.
   - **What it picks**, in order of preference, from books you haven't started and haven't finished:
     1. books on your Want to read shelf or on a shelf you made;
     2. the next unstarted book in a series you've finished a book of;
     3. any unstarted book in the library.
   - **The pick changes once a day** and differs per person: chosen from the first non-empty group with
     a random choice seeded by the person and the server's date.
   - **"Another pick"** shows the next candidate (cycling through the group, then the next group); it
     doesn't change tomorrow's pick. It lasts until the page is reloaded.
   - **The line under the author** says why it was picked: "On your Want to read shelf", "On your
     shelf Comfort reads", "Next in Simon Snow, which you've been reading", or "You haven't started
     this one yet". If the book is in a series, "Simon Snow, book 1." comes first.
   - **Start reading** opens the reader (audiobooks: **Play**); the cover and title open the book's page.
   - If there are no candidates at all, only Recently added shows, full width.
4. **Your series**: one row of tiles, each three fanned covers (the first three in series order), the
   series name and "N books". Up to 6 tiles, the series most recently added to first; "All N series"
   opens the stacks grouped by series. A tile opens that series in the stacks.
5. **Genres**: up to 6 tiles in a grid (name and "N books"), the most common tags with at least 3 books,
   skipping catch-alls: General, Fiction, Nonfiction, Media Tie-In. A tile opens the stacks filtered by
   that tag.
6. **Browse the whole library**, as now.

Kept, unchanged in look: **On this device** (offline downloads, only when there are some).

**Your shelves** (my call, not in the mockup): shelves you made, plus Incomplete and Finished, become one
row of tiles like the series tiles, instead of a row of covers each. Shown only when one has books.

**Your settings → Home rows** keeps working: the kinds become Continue, From your shelves today, Recently
added, Your shelves, Your series, Genres. Existing saved orders keep their order; the new pick slots in
just before Recently added and moves with it (they share a band, so hiding one widens the other).

## The Overview (Library settings, admins only)

At the very top of Library settings, above the existing links (Activity, Library check, Approvals…).

- **Figures:** books, authors, series, people, hours read and listened (since recording began), and size
  on disk (sum of the library's file sizes; LibriVox audiobooks take none).
- **A sentence for the last 7 days:** "6 hr 25 min of reading and 1 hr 55 min of listening this week,
  by 2 people. 2 books are checked out, and 1 person is reading right now." Parts with nothing to say
  are left out; with no recorded time at all it reads "Reading time is recorded from today."
- **Bars for the last 14 days**, oldest left, today right and a little lighter. Each bar stacks reading
  (brass, `#c9a27a`) with listening (teal, `#4e8c8a`) on top. A key names both colours; "2 weeks ago" and
  "Today" sit under the ends. Each bar has a text label for screen readers and a tooltip with the
  day and both times.
- "Reading right now": anyone whose reading or listening place was saved in the last 10 minutes.
- On a phone the figures wrap three to a row and the 14 bars narrow.

### Recording reading and listening time

- A new table keeps seconds per person, per day (the server's local date), per kind (reading or
  listening).
- Every place save Loft already receives adds the time since that person's previous save of the **same
  book**, capped: at most 5 minutes for reading (a page can take a while; a book left open all
  afternoon counts 5 minutes), at most 60 seconds for listening (the player saves every 15 seconds
  while playing, so a long pause counts at most a minute). The first save of a session adds nothing.
- The kind comes from the book: LibriVox audiobooks are listening, everything else reading.
- Saves made offline arrive later with their own times and count on the day they happened. A save
  older than the one already kept adds nothing.
- Time recorded is kept indefinitely (it's a few rows a day). It starts empty at the update, so the
  bars fill over the following two weeks.
- No per-book breakdown is stored: only person, day, kind and seconds.

## Constraints

- Vanilla JS, no build step; style.css as the one stylesheet; existing colours and fonts.
- The new table goes through the existing schema setup in `db.py` and is included in backups like the
  rest of the database.
- Works on phones and in the desktop app and Loft Lite (same web app).

## My calls, for the user to check

- Your shelves become tiles rather than disappearing.
- Up to 6 series tiles and 6 genre tiles; catch-all tags skipped.
- Reading caps of 5 minutes and listening caps of 60 seconds per save.
- "Another pick" isn't remembered past a reload.
- The Overview counts LibriVox audiobooks in "books" only if someone has started one (they aren't in the
  library otherwise).

## Left to the builder

- Exact tile sizes and spacing (follow the mockup), tooltip wording, the endpoint shapes, and how the
  stacks are opened filtered by series or tag (reuse what home row "See all" links do today).
