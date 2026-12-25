# The Grand Comics Database as a slow background source — design (small)

## Why
Comic Vine and Metron know modern comics well and old ones poorly. The owner's LibGen batches are full
of old American comics (Dell's *Four Color*, *Little Lulu*, Gold Key titles) that neither finds. A
throwaway test found the owner's Pinocchio exactly in the Grand Comics Database (comics.org):
*Four Color* (1942 series) #1203, Dell, Chase Craig and Carlo Collodi. But the database throttled after
36 requests in two minutes ("expected available in 1084 seconds"). So: a source that works slowly, in
the background, for comics nothing else identified.

## Approaches
1. **A slow background source (chosen by the owner).** Asked by the inbox and autofill only, for
   comics Comic Vine and Metron didn't settle, paced far under the database's limit.
2. A downloaded copy of the whole database: instant and unlimited, but needs an account, and is large
   and changes. Not now.
3. Leave it out.

## What gets built
- **`loft/gcd.py`**, like `comicvine.py`: `search(cfg, *, title, hints) -> list[dict]` returning
  candidates in Loft's usual shape, with `source: "Grand Comics Database"`.
  - **Finding the series:** search series by name, read every page of the answer, and keep series whose
    name matches (ignoring "The", punctuation and case). It skips collected editions and prefers English,
    American or British series whose years include the comic's year. A series answer lists all its
    issues, so it's remembered for a week: the next issue of the same series costs one request.
  - **Finding the issue:** the issue whose number matches (variants skipped), fetched for its details.
  - **Details used:** series and number, the issue's title, cover date, publisher (indicia publisher),
    writers and pencillers as authors, page count and ISBN. Each match links to its comics.org page.
- **Pace:** at most one request every 30 seconds. When the database throttles, Loft rests for exactly
  as long as it says (or an hour if it doesn't say), and nothing else is asked in that time. Answers
  are remembered for a day, series for a week.
- **Where it's used:** in the inbox and autofill, after Comic Vine and Metron, only for comics they
  didn't settle. Not in **Look up details**, which would wait minutes.
- **Sureness:** the same rules as the other comic sources. Series and number agree, plus the year or
  publisher; or its cover matches the comic's. Cover text alone needs the closer cover, as before.
- **Covers:** its cover pictures are only compared, never kept as a book's cover. The comic's own first
  page stays its cover. `files1.comics.org` joins the hosts the cover comparison may fetch from.
- **Settings:** a **Grand Comics Database** switch in Library settings beside Comic Vine and Metron. It's
  on by default, needs no account, and is greyed out while online lookups are off. Under it: "Slow:
  used in the background for comics Comic Vine and Metron don't know."
- **Credit:** books it filled say "Details from the Grand Comics Database", linking to the issue, as
  its CC BY-SA licence asks.

## My calls (the owner can change them)
- 30 seconds between requests, about 2 comics a minute at best. A batch of 1,000 old comics takes a day
  or two. Cost if wrong: if the limit is tighter, Loft is throttled now and then, and rests as told.
- Background only: **Look up details** doesn't ask it.
- On by default.
- Its covers are compared but never used as the book's cover.
- Its credits only fill writers and pencillers, like Comic Vine's.

## Not now
A downloaded copy of the database; manga (it barely covers it); Look up details.
