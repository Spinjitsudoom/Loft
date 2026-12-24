# Comic details: Comic Vine, Metron, and what comic files already say

Date: 2026-12-24. Status: for approval. Look up details now replaces what a picked match has (owner's choice).

## Why

Comics in Loft get poor details today. The owner's example is Dell's *Four Color* #1203,
*The Wonderful Adventures of Pinocchio* (March 1962, Disney film adaptation, script Chase Craig
after Collodi, art Walt Kelly). Loft has it as "The Wonderful Adventures of Pinocchio" by
"Walt Disney", published 1939, with no publisher and no series. The 1939 most likely came from a
lookup that matched Collodi's novel. Comics are only looked up in the book sources (Hardcover,
Google Books, ISBNdb, Open Library) plus AniList, which knows manga, not Western comics.

What the owner wants from a comic lookup: the real series and issue number (*Four Color* #1203),
the publisher (Dell) and date (March 1962), the writers and artists, a description, and the
issue's own cover. Comic Vine and Metron are the two databases that have this.

## Goals

- Comic Vine and Metron become lookup sources for comics (CBZ, CBR, CB7), in **Look up details**
  and in autofill, next to the existing sources.
- When Loft scans a comic, it reads what the file already says: `ComicInfo.xml` inside the archive,
  and the file's name when it follows a common comic naming pattern. This works with lookups off.
- A comic like the Pinocchio example finds its issue: by its own title, narrowed by the year,
  month and publisher the file name gives.

## Non-goals

- A separate comic picker (choose the series, then the issue from a grid). Considered and not
  chosen; see Approaches.
- Writing anything back into comic files. Loft never changes book files.
- Story arcs, characters, teams, variants and reading order. Only the details Loft already has
  fields for.
- Grand Comics Database and other comic sources.
- Ebooks, PDFs and audiobooks: they are not asked of Comic Vine or Metron.

## Anti-goals (would make this a failure even if it works)

- Autofill putting the wrong issue's details on a comic. A comic left unfilled is better than a
  wrong one: autofill only takes a match it is sure of (rule below).
- Getting the owner's Comic Vine key revoked or blocked: stay inside Comic Vine's stated limits
  and never send more than one request a second.
- Showing Comic Vine's details without the link back its terms ask for.
- Sending keys or the Metron password to the browser, or putting them in logs.

## Constraints and facts

**Comic Vine** (comicvine.gamespot.com/api):
- Needs a free API key from a Comic Vine account; non-commercial use only.
- Officially supports 200 requests per resource per hour, and blocks clients that make too many
  requests per second ("velocity detection").
- Terms ask for a link back to Comic Vine on any page that uses its data, and suggest caching
  responses.
- Issue search: `/search/` with `resources=issue`; issue lists filter by name, issue number,
  volume and cover date. Writers and artists (`person_credits`) come only from an issue's own
  page (`/issue/4000-ID/`).
- Publisher and start year belong to the volume (series run), not the issue: one more request per
  volume. Cache volumes.
- Comic Vine calls a series run a "volume". *Four Color* (Dell, 1942) is one volume.

**Metron** (metron.cloud):
- Needs a free account; Loft signs in with its username and password (HTTP Basic auth).
- Limits: 20 requests a minute and 5,000 a day per account. 429 with Retry-After when exceeded.
- Issue lists filter by `series_name`, `number`, `series_year_began`, `publisher_name`,
  `cover_year`, `cover_month`, `upc`. Searching by an issue's own title is not documented, so
  Metron is asked by series (and number, year) only.
- Lists return a light record; credits, description and the full cover come from
  `/api/issue/{id}/`.
- Metron's own reference docs block automated readers, so exact field names must be confirmed
  against a real response once the owner has an account (see "Left to the builder").

**Loft today:**
- `lookups.search(cfg, title, author, isbn, comic, lang)` asks every source in parallel and lists
  matches by source. A match is a dict with `source, title, authors, published, publisher,
  language, isbn, tags, description, cover_url, thumb_url`, and optionally `series, series_index`.
  The Look up details list already shows "· Series #N".
- Keys live in Library settings (`libsettings`), are checked with one request when saved, and the
  browser only learns whether one is saved.
- Autofill fills only fields a book is missing, from a match `autofill.is_sure()` accepts. That
  rule needs a matching author, which comics rarely have (Loft's "Walt Disney" against Comic Vine's
  "Chase Craig").
- Loose comic files get their details from the file name only (`filemeta.read_file_meta` returns
  the name for CBZ/CBR/CB7).
- Books have one `authors` list; there are no roles.
- Covers from lookups are fetched by the server only from known image hosts (`openlibrary.fetch_cover`).

## Approaches

1. **Two more sources in the existing lookup (chosen).** Comic Vine and Metron join the sources
   Loft asks for comics. Matches show in the same Look up details list, and autofill can use them.
   Scans read `ComicInfo.xml` and comic file names so matches are surer.
   Trade-off: a common title brings back many issues, so picking the right one depends on the year,
   publisher or number Loft knows.
2. **A comic picker**, like collectors' tagging tools: choose the series, then the issue from
   covers. Most accurate for modern issues with generic titles. But it's a new two-step screen,
   and autofill can't use it, so every comic needs a person.
3. **Option 1 now, the picker later** if some comics keep matching wrong.

The owner chose option 1.

## Design

### 1. What comic files already say (at scan, no network)

For CBZ, CBR and CB7, `read_file_meta` reads, in this order, each filling only what's still empty:

1. **`ComicInfo.xml`** (the ComicRack format), from the archive root or any folder, read with
   the existing archive reader (zip, rar, 7z):
   - `Title`, `Series`, `Number`, `Volume`, `Year`/`Month`/`Day` (as the date), `Publisher`,
     `Summary` (as the description), `LanguageISO`, `Genre` (as tags);
   - `Writer` then `Penciller` (comma-separated names) as authors;
   - `GTIN` as the ISBN, when it is one.
   When `Title` is empty, the title is "Series #Number".
2. **The file name**, when it follows one of these patterns:
   - `Title -- Series, Volume N, YYYY mon -- Publisher` (the owner's Pinocchio file): title,
     series, year and month, publisher. "Volume N" is the series' run, kept for searching, not
     the issue number.
   - `Series 004 (2015)`, `Series #4 (2015)`, `Series v2 012 (1999) (digital) (Group)`: series,
     issue number, year; bracketed tags after the year are ignored.
   - Anything else: the name is the title, as today.

Existing comics are read again once after the update, filling only empty fields.

### 2. Comic Vine and Metron as sources

Two new modules, `comicvine.py` and `metron.py`, shaped like `hardcover.py`: a `key(cfg)`
(the saved key or account), and `search(cfg, *, title, author, series, number, year, month,
publisher) -> list[dict]` returning matches in Loft's usual shape plus `series`, `series_index`
(the issue number), and `link` (the issue's page on that site).

`lookups.search` gains the comic hints (series, number, year, month, publisher) and, for comics,
asks Comic Vine and Metron first, then the book sources, then AniList. Neither is asked when
online lookups are off, when the book isn't a comic, or when its key isn't saved.

**Comic Vine search:**
- With a series and number: find the volume by name (narrowed by start year and publisher when
  known), then its issue with that number.
- Otherwise: search issues by the title.
- Rank results by: words of the title in the issue's name or its volume's name, then the year and
  month agreeing, then the publisher, then the number.
- Fetch the full issue (credits, description) and its volume (publisher, start year) for the top
  5 only.
- At most one request a second. Cache answers for a day (volumes for a week), so asking again
  doesn't spend the hourly allowance.

**Metron search:**
- Only with a series: `series_name` plus the number, cover year and month, publisher and
  `series_year_began` when known. With only a title, it tries the title as the series name (right
  for modern issues whose title is the series).
- Fetch the details of the top 5.
- At most 20 requests a minute. Honour 429 and Retry-After.

**A match from either:**
- Title: the issue's own name, else "Series #N".
- Series and issue number.
- Authors: writers, then pencillers/artists. Inkers, colourists, letterers and editors are left out.
- Published: the cover date (YYYY-MM, or YYYY-MM-DD when known).
- Publisher, description (HTML tidied to text as the other sources do), and the cover image.
- Source "Comic Vine" or "Metron", and the issue's page as `link`.

Comic Vine's and Metron's image hosts are added to the cover fetcher's known hosts.

### 3. Autofill: a sureness rule for comics

For a comic, autofill uses a match from Comic Vine or Metron only when all of these hold:
- **The title agrees:** every meaningful word of Loft's title is in the issue's name, or in
  "volume name + issue name", or the other way round.
- **At least one more thing Loft knows agrees,** and **nothing Loft knows disagrees:** the issue
  number, the year (the cover year, give or take one, since cover and on-sale dates differ), the
  publisher.
- **It's the only match that passes**; two passing matches means unsure.

The book sources keep today's rule. Autofill still fills only empty fields.

When a Comic Vine key or Metron account is saved for the first time, comics that autofill marked
"unsure" or found nothing for are asked again. Comics already filled (like the Pinocchio, filled
from the novel) are left alone; their owner fixes them with Look up details.

Autofill paces comic sources by their limits. When a source says it's limited, autofill stops
asking it until the next pass.

### 4. Library settings

In the online lookups part of Library settings, next to Hardcover:
- **Comic Vine key:** one field, with a line saying it's free from a Comic Vine account and for
  personal use.
- **Metron account:** username and password fields.

Each is checked with one request when saved, as the others are. The password is stored like the
other keys, never sent to the browser or logged; the browser only learns that one is saved.

### 5. Credit and link back

When a Comic Vine or Metron match is applied (by Look up details or autofill), Loft keeps which
source it was and the issue's page. The book page then shows "Details from Comic Vine" (or
Metron), linking to that page. Comic Vine's terms ask for this. In the Look up details list,
"From Comic Vine" links to the issue's page too.

New book fields: `details_source TEXT` and `details_link TEXT`, both empty by default.
Editing a book by hand doesn't clear them; saving after picking a match from another source clears them.

### 6. Picking a match in Look up details replaces what it has (the owner's choice)

Today picking a match only fills empty fields ("Only empty fields are filled"). That changes, for
every source, not just comics:
- Every field the match has a value for is put in the form, over what's there: authors, series and
  number, published, publisher, language, ISBN, tags, description, and the cover.
- The title stays as it is. Fields the match has nothing for are left alone.
- The list's note says so ("Picking one puts its details in the form; Save keeps them").
- Nothing is kept until Save, as now, so the form can be checked first.
- When the picked match is from Comic Vine or Metron, Save records its source and link (section 5);
  picking a match from another source and saving clears them.

Autofill is unchanged: it still fills only empty fields.

### 7. Settled after the builder check

- **Hints come from the file too.** When a comic is looked up (by hand or by autofill), Loft reads
  the file's `ComicInfo.xml` and name at that moment and uses their series, number, year, month and
  publisher to search and rank, ahead of the book's stored values. They only steer the search;
  nothing is saved from them unless a match is applied. (The Pinocchio's stored 1939 would
  otherwise push #1203 down.)
- **The one-time re-read respects locks.** A field an admin set (locked) is never changed by it,
  even when empty.
- **The same issue from both sources is one match.** Matches with the same series, issue number
  and cover year are merged before the "only one" check. Comic Vine's details win where both have
  them; Metron fills what Comic Vine lacks; the credit goes to Comic Vine.
- **Book sources don't autofill comics once a comic source is set up.** With a Comic Vine key or
  Metron account saved, autofill fills a comic only from Comic Vine or Metron, never mixing in the
  book sources' matches. Without either, today's behaviour stays. Look up details still lists the
  book sources' matches after the comic ones.
- **A limited source makes comics wait, not fail.** When Comic Vine or Metron says it's limited
  mid-pass, the comics not yet asked stay waiting for the next pass, without using up one of their
  tries.

## What success looks like

- In Look up details for the Pinocchio comic, with a Comic Vine key saved, the top match reads
  roughly "Walt Disney's The Wonderful Adventures of Pinocchio · Four Color #1203 · Dell · 1962-03",
  with Walt Kelly and Chase Craig and the issue's cover. Using it fills series *Four Color* #1203,
  publisher Dell, date 1962-03, and the description.
- A comic whose CBZ carries `ComicInfo.xml` shows its series, number, writers and publisher right
  after a scan, with lookups off.
- Autofill never fills a comic from a match it isn't sure of, and the Comic Vine key never gets
  blocked.

## Left to the builder

- The exact Comic Vine and Metron field names, confirmed against real responses. Metron's docs
  couldn't be read automatically. Tests use recorded responses.
- How hints travel from the edit form to the lookup (query parameters on the existing lookup
  request are fine).
- Cache storage (in memory is fine).
- The exact wording of settings lines, as long as it's plain.

## Calls I made (for the owner to check)

1. **Comic sources come first for comics,** ahead of Hardcover and the rest.
2. **Writers and pencillers/artists both go in Authors,** since Loft has no roles. Inkers,
   colourists, letterers and editors are left out.
3. **Metron is asked by series only;** with only a title, the title is tried as the series name.
4. **Top 5 results get their full details,** to stay inside Comic Vine's limits.
5. **Comics already filled aren't redone;** only unsure and not-found comics are asked again when
   a key is first saved.
6. **The Metron password is stored on the server like the other keys.**
7. **The book page credits Comic Vine or Metron with a link,** which adds two book fields.
8. **Two different issues that both pass the comic rule count as unsure;** the same issue from
   both sources is one match, with Comic Vine's details and credit.
9. **The file's own name and `ComicInfo.xml` steer every comic lookup,** ahead of stored values.
10. **Book sources stop autofilling comics once a comic source is set up.**
11. **A rate-limited pass leaves the rest waiting** for the next pass.
12. **Authors are replaced too** when a match is picked (the owner chose "replace what it has"
    and didn't ask to keep authors), so the Pinocchio's "Walt Disney" becomes Chase Craig and Walt Kelly.
