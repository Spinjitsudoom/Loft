# Matching comics by their cover: design

## Why

Many comics from LibGen torrents have hash names, and about one in six has nothing to search with inside either: its pages are just `001.jpg`, `002.jpg` and so on. Those comics can't be matched today, so they all land on the Inbox page for the owner to name by hand. Comics that do name themselves can still be matched to the wrong issue, such as a reprint, a variant or a different series with the same name.

The cover page usually says what the comic is. In a test on 12 random hash-named comics from `1168000`, an OCR engine read things like "VALIANT … 28th MARCH, 1964", "USAVENGERS #1 … MARVEL" and "Valiant and TV21, Issue #64" from the covers. Comic Vine and Metron also have a picture of every issue's cover, so Loft can check a candidate by comparing covers.

The owner chose to do **both**:
1. compare the file's cover with the candidates' covers;
2. read the text printed on the cover.

They chose to ship the text reading **as an optional add-on**, so that downloads stay small.

## Goals

- **Autofill and the inbox use the cover.** A comic whose cover matches exactly one candidate is sure, and gets filed or filled by itself. A candidate that is sure by its name, but whose cover clearly differs, is not sure.
- **Comics with nothing to search by get a search from their cover text.** That covers hash names with `001.jpg` pages.
- **Look up details lists cover matches first,** labelled "Cover matches".
- **Downloads stay small.** The cover comparison is built in, since it needs only Pillow, which Loft already has. The text reading is an add-on, downloaded only when the admin switches it on.

## Non-goals

- Reading text from books, PDFs, or comic pages other than the cover.
- Finding a comic from its cover alone. Comic Vine and Metron have no search by picture, so the comparison only checks candidates found some other way.
- Reading covers on the desktop app or Loft Lite. Only the server reads covers.
- Using a graphics card. The engine runs on the processor.

## Anti-goals

- **Making a wrong match sure.** Cover text alone never makes a match sure. Only a cover match, or today's name-based rules, can do that.
- **Breaking Loft when the add-on is missing, damaged or out of date.** Loft then behaves as it does today, and Library settings says what's wrong.
- **Slowing Loft while it reads.** The reading runs in a separate process at low priority, one cover at a time.

## Approaches considered

1. **Cover comparison only.** It's cheap and needs nothing new, but comics with nothing to search by stay unmatched.
2. **Cover text only.** It finds candidates, but can't confirm them: text like "#1 MARVEL" fits hundreds of issues.
3. **Both (chosen).** The text finds candidates and the comparison confirms them.

For the text, the owner chose an **add-on over building it in**. Built in, it would add about 100 MB to every server download (the Windows setup goes from 37 MB to about 130 MB). The cost of the add-on is a separate pack per system and a download step.

For the engine, **RapidOCR on ONNX Runtime (chosen)** read drawn cover lettering well in the test, at 0.4–2 seconds per cover on the owner's PC. It installs from pip with wheels for every target, including Python 3.14. Tesseract is smaller, but reads drawn lettering much worse and is awkward to bundle on Windows and macOS.

## Design

### 1. Which picture is the cover

`comics.cover_page(path) -> str | None` picks the cover from `page_names(path)`:
- A page whose name says it's the cover (`cover`, `fc`, `00`, `000`) wins.
- Otherwise it takes the first page, skipping scanner or credit pages: names containing `credit`, `scan`, `tag`, `dcp`, `pyrate`, `zone`, `empire`, or pages under 20 KB.
- It looks at no more than the first 3 pages.

The rest of Loft keeps using the same cover as today: this function is only for matching. (Builder's choice: whether to also use it for the comic's own cover. It's not required.)

### 2. Cover fingerprints and comparison (built in)

A new module, `covermatch.py`:
- **`fingerprint(image_bytes) -> int`:** a 64-bit difference hash. Grayscale, resized to 9×8; each bit says whether a pixel is brighter than its right-hand neighbour. Before resizing, it trims plain borders (scans often have white or black margins).
- **`distance(a, b) -> int`:** the Hamming distance, 0–64.
- **`MATCH = 10`, `DIFFERS = 22`.** A distance of 10 or less is "the same cover". A distance of 22 or more "clearly differs". Anything in between counts as neither. The builder may tune these two numbers against real covers, and must write down the values chosen.
- **`compare(cfg, cover_bytes, candidates) -> dict[candidate index, distance]`:**
  - Downloads each candidate's `thumb_url` (Comic Vine `medium_url`, Metron `image`), at most 6 candidates per comic, one download at a time, at most 1 a second per host.
  - Only from `comicvine.gamespot.com`, `metron.cloud` and their image hosts, over https, at most 2 MB each, and only if the answer is a picture.
  - Remembers each picture's fingerprint by URL in a new table, `cover_prints(url PRIMARY KEY, print INTEGER, fetched_at)`, so a picture is never downloaded twice.
  - A failed download counts as "no comparison" for that candidate and is never an error.

**Where it's used:**
- **Inbox and autofill:** for comics, after the comic sources answer.
  - Exactly one candidate at `MATCH` or closer → that candidate is sure, even if the name rules weren't.
  - A candidate that's sure by name, but `DIFFERS` from the cover → not sure. The file waits for the owner with the reason "Its cover doesn't match <series> #<n>".
  - Two or more at `MATCH` (a variant and its reprint, say) → the closest wins if it's at least 4 closer than the next. Otherwise the owner picks.
  - A comic the inbox files as sure by its name alone (series, number and year), without asking a comic database, is filed as today. It isn't compared.
- **Look up details:**
  - Candidates at `MATCH` or closer come first, with "Cover matches" in their source line.
  - Candidates that `DIFFER` keep their place without a label.
  - Comparing must not hold the list up for more than 3 seconds: candidates that weren't compared in time are shown unlabelled.

### 3. Reading the cover's text (optional add-on)

**The switch.** Library settings gets a **Read text on comic covers** switch, off by default, next to the comic sources. Under it, one line of state:
- "Not installed"
- "Downloading… 40 of 102 MB"
- "Ready"
- "Couldn’t install: <reason>. Try again"
- "Needs updating for this version of Loft"

Turning the switch on downloads and installs the pack. Turning it off stops using the pack, and offers **Remove** to delete it.

**The pack.**
- It holds RapidOCR, ONNX Runtime, OpenCV (headless), NumPy, Shapely, pyclipper and the three small PP-OCR models, built for one system and Python 3.14.
- It's published once per pack version as a GitHub release, with tag `covertext-<n>` on Spinjitsudoom/Loft.
- Each release has these assets:
  - `loft-covertext-<n>-windows-x64.zip`
  - `loft-covertext-<n>-macos-arm64.zip`
  - `loft-covertext-<n>-linux-x64.zip`
  - `loft-covertext-<n>-linux-arm64.zip` (for the Docker arm64 image)
  - `SHA256SUMS`
- The server code carries the pack version it needs (`COVERTEXT_PACK = 1`) and the expected checksums. A pack whose checksum doesn't match is refused.
- The pack changes only when its contents do, so normal Loft updates don't re-download it. A release workflow job, run by hand, builds and publishes a new pack version. It's not part of every release.
- **The pack release must never look like a Loft update.** It's published with `make_latest: false`, and the server's update check ignores tags that don't start with `v`.
- It installs into `<data dir>/addons/covertext-<n>/`, unpacked to a temporary folder first and renamed once complete.

**Running it.**
- Text is read in a **separate worker process**, never inside the server:
  - **Frozen builds:** the server starts its own executable with `--cover-text-worker <pack dir>`.
  - **Source installs:** it runs `sys.executable -m loft.covertext_worker <pack dir>`.
- The worker adds the pack to `sys.path`, loads the engine once, and reads covers sent to it one at a time over stdin and stdout (JSON lines with the picture bytes base64-encoded). It exits after 5 minutes with no work.
- It runs at low priority: `nice` on Linux and macOS, below-normal on Windows.
- If the worker crashes, the cover is skipped, and the server tries again with a new worker after 10 minutes.
- **Source installs whose Python isn't 3.14** can't use the pack. If `rapidocr` and `onnxruntime` are already importable, Loft uses them as they are. Otherwise the state line reads "Install it with: uv pip install 'loft[covertext]'", and `pyproject.toml` gains that optional extra.
- **Docker:** the pack downloads into the data volume, like any other install.

**Frozen builds and the pack.** PyInstaller bundles only the parts of Python's standard library that Loft itself imports. The pack's libraries may need others (such as `logging.handlers`, `ctypes` or `unittest`), so frozen builds must include the whole standard library. Each server build job in CI ends with a smoke test: it starts the built server's worker with the pack for that system, and reads a sample cover from the test fixtures.

**Using the text.** `covertext.hints(text_boxes) -> Hints` turns what was read into search hints:
- **Title:** the words of the tallest boxes in the top third of the cover, joined in reading order, up to 6 words.
- **Number:** `#12`, `No. 12`, `Issue 12`, `Vol. 2 #12`.
- **Date:** "28th March, 1964", "March 1964", "Mar 1964", or a year from 1900 to 2039 on its own.
- **Publisher:** from a short list of names (Marvel, DC, Dell, Gold Key, Harvey, Archie, Charlton, EC, Fawcett, Image, Dark Horse, IDW, Valiant, Fleetway, IPC, DC Thomson, Viz, Kodansha, Shueisha, Tokyopop and others).
- **Prices** ("3p", "12¢", "$3.99") are ignored.

**When it's used.** For comics only, in the inbox and autofill, when the comic has no series and number from its name, the names inside it, or `ComicInfo.xml`. Its hints then go to Comic Vine and Metron, and their answers go through the cover comparison. Text alone never makes a match sure.

What was read is kept per file in a new table, `cover_text(file_id PRIMARY KEY, text, read_at)`, so a cover is read once. The Inbox page shows it under Loft's best guess ("Its cover says: VALIANT · 28th March 1964") to help the owner name it by hand.

### 4. Saying when a comic source didn't answer

Look up details today stays silent when Comic Vine or Metron fails while other sources answer, as happened in the owner's Uncanny X-Men search. It will show a line above the list: "Comic Vine didn’t answer: <reason>". The inbox and autofill already record failures. This only changes what Look up details shows.

## Constraints

- Server only; the desktop app and Loft Lite are unchanged.
- No new dependency in the base install. Pillow is already there.
- The pack is downloaded only after the admin switches it on, and only from GitHub releases of Spinjitsudoom/Loft, checked against checksums in the server code.
- Keys and passwords never reach the worker, the logs or the browser.
- Loft still never changes files in the books folders.
- Copy follows Loft's existing style: sentence case and curly apostrophes.

## Left to the builder

- The exact border-trim rule, and tuning `MATCH` and `DIFFERS` (both recorded).
- How the release job builds each pack (`uv pip install --target`, then zip), as long as the four platforms and the checksum file are produced.
- How the settings line updates while downloading (polling is fine).
- The full publisher list.

## Calls I made (for the owner to check)

1. The comparison only checks the first 6 candidates for each comic.
2. Two matching covers need a gap of at least 4 before Loft picks one by itself.
3. A cover that clearly differs blocks a match that's sure by name.
4. The pack has its own version, so Loft updates don't re-download it.
5. The worker process stops after 5 idle minutes, to give its memory back.
6. The Inbox page shows the cover text to help you name a comic.
7. Look up details says when Comic Vine or Metron didn't answer.
