# Stacks: covers with a pull-out, and missing covers found

Short design, 2026-12-23. Approved look: the mockup `faces-mockup.html`
(covers on the shelf, details sliding out beside the chosen one), at
184 px wide covers.

## Why

The owner tried four spine designs (cloth, three printed looks, then
"a real shelf" with a design per kind of book) and none felt right. What
they did like was the way a book's details slide out beside it. So the
stacks keep that pull-out and show covers, bigger than today, and books
that have no cover get one from Open Library so the shelf has no blanks.

## What changes

**The stacks show covers only.**
- Spines go, and so does the Spines/Covers switch in the stacks' bar.
  Anyone who had chosen Spines simply gets covers.
- Covers are 184 px wide on a computer and 150 px on a phone (today's
  covers view: 128 and 104). Shelf heights grow to match: rows of
  304 px, and 256 px on a phone.
- Case signs, dividers between series, filters and sorting stay as they
  are.

**Clicking a cover slides its details out beside it.**
- The panel holds the title, the author, a line with the series
  ("Book 3 of Wayward Children") or nothing, and **Read** and **About**.
- The chosen cover stays on the shelf, lifted a little and outlined in
  brass, so the cover isn't shown twice (today's pull-out shows a second
  copy of it).
- Clicking the cover again, pressing Escape, or choosing another cover
  puts it back. Enter or Space on a focused cover opens it, as today.
- On a phone the panel is narrower (as in the mockup) and the row
  scrolls so the panel is in view.

**Books without a cover get one from Open Library.**
- A background job looks for covers for books that have none: no cover
  in the file, none set by an admin, none from autofill.
- For each such book it tries, in order:
  1. The book's ISBN: `covers.openlibrary.org/b/isbn/<isbn>-L.jpg?default=false`.
     Open Library allows 100 of these every 5 minutes per server, so the
     job waits 4 seconds between them.
  2. An Open Library search by title and author. Only a match Loft is
     sure of (the same `is_sure` test autofill uses) counts; its cover
     comes by cover ID, which has no limit.
- It never replaces a cover a book already has, and an admin's "cover"
  lock keeps it out.
- It runs only while online lookups are on, whether autofill is on or
  off. Audiobooks (LibriVox) are skipped: they come with covers.
- Each book is tried once. Books it couldn't find are tried again after
  30 days, in case Open Library has gained the cover. A book whose cover
  is removed, or that's added later, is picked up on the next pass.
- Found covers are stored exactly as if an admin had set one, so they
  show everywhere (home rows, book pages). Activity gets one entry per
  pass ("found covers for 12 books"), not one per book.

**The spine code is removed:** the colour picking from covers, the title
fitting, the background job that coloured spines, and their tests. The
database's `spine_colors` column stays, unused, so nothing needs
migrating.

## Not changing

- Home rows, book pages and the reader keep their cover sizes.
- No page counts (they were only for spine thickness).
- Autofill keeps fetching covers as it does now; this job fills the
  gaps it leaves (books set aside when autofill was switched on, books
  it wasn't sure of, matches with no cover, autofill switched off).

## Approaches considered

1. **A separate cover-finding job (chosen).** Small, does one thing,
   works with autofill off, and can pace itself for Open Library's ISBN
   limit.
2. **Extend autofill to fetch covers for every book.** Less code, but it
   would need autofill switched on, and autofill deliberately never
   touches books that were in the library before it was switched on.
3. **Fetch covers while the stacks are drawn.** Instant to build, but a
   big library would hit Open Library's limit at once, and every
   member's browser would be asking Open Library.

## Left to the builder

- Where the job's per-book "tried" record lives (a small table is
  fine).
- Exact animation timing of the pull-out (today's is fine).
- How the stacks' keyboard focus moves into the panel's buttons.
