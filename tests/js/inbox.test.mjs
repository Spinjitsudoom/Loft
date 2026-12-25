// The Inbox page's pure parts (src/loft/web/js/inboxview.js).
import { test } from "node:test";
import assert from "node:assert/strict";
import { fileBody, itemFields, summaryLine } from "../../src/loft/web/js/inboxview.js";

test("summaryLine leaves out empty counts and writes thousands", () => {
  const s = { counts: { filed: 2904, lookup: 412, need: 280, failed: 7, copy: 61, notbook: 48, same: 0 },
    waiting_for: ["Comic Vine"] };
  assert.equal(summaryLine(s), "Filed 2,904 · Waiting for Comic Vine 412 · Need you 287 · Copies 61 · Not books 48");
  assert.equal(summaryLine({ counts: {}, waiting_for: [] }), "");
  assert.equal(summaryLine({ counts: { lookup: 3, cantopen: 2, same: 1 }, waiting_for: [] }),
    "Waiting for a lookup 3 · Already in the library? 1 · Can’t open yet 2");
});

test("itemFields gives title and authors for a book", () => {
  const f = itemFields({ fmt: "epub", guess: { title: "Spirit Eyes", authors: ["Lynn Hones", "B. Other"] }, hints: {} });
  assert.deepEqual(f, { kind: "book", values: { title: "Spirit Eyes", authors: "Lynn Hones, B. Other" } });
  const hash = itemFields({ fmt: "pdf", guess: { title: "9232114fcf5d3f3465bc97ca214596f0", authors: [] }, hints: {} });
  assert.equal(hash.values.title, "");
});

test("itemFields gives series, number and year for a comic", () => {
  const f = itemFields({ fmt: "cbr", guess: { title: "Uncanny X-Men #250" }, hints: { series: "Uncanny X-Men", number: "250", year: null } });
  assert.deepEqual(f, { kind: "comic", values: { series: "Uncanny X-Men", number: "250", year: "" } });
  assert.deepEqual(itemFields({ fmt: "cbz", guess: {}, hints: {} }).values, { series: "", number: "", year: "" });
});

test("fileBody locks only the fields shown", () => {
  const book = fileBody("book", { title: " Spirit Eyes ", authors: "Lynn Hones, B. Other" }, null);
  assert.deepEqual(book, { details: { title: "Spirit Eyes", authors: ["Lynn Hones", "B. Other"] }, locked: ["title", "authors"] });
  const comic = fileBody("comic", { series: "Valor", number: "3", year: "1955" }, null);
  assert.deepEqual(comic, { details: { title: "Valor #3", series: "Valor", series_index: 3, published: "1955" },
    locked: ["title", "series", "series_index", "published"] });
  assert.deepEqual(fileBody("comic", { series: "Valor", number: "", year: "" }, null),
    { details: { title: "Valor", series: "Valor" }, locked: ["title", "series"] });
});

test("fileBody keeps a picked match's other details", () => {
  const match = { source: "Comic Vine", title: "Valor #3", authors: ["Al Feldstein"], series: "Valor", series_index: 3,
    publisher: "EC", published: "1955-07", description: "An issue.", tags: [], link: "https://comicvine.gamespot.com/x/4000-1/" };
  const { details, locked } = fileBody("comic", { series: "Valor", number: "3", year: "1955" }, match);
  assert.equal(details.description, "An issue.");
  assert.equal(details.publisher, "EC");
  assert.deepEqual(details.authors, ["Al Feldstein"]);
  assert.equal(details.published, "1955-07");          // the match's fuller date, when the year agrees
  assert.equal(details.details_source, "Comic Vine");
  assert.deepEqual(locked, ["title", "series", "series_index", "published"]);
});

// ---------- uploading into the inbox ----------
import { progressLine, relPath, skipHidden } from "../../src/loft/web/js/inboxview.js";

test("relPath keeps a folder path and falls back to the name", () => {
  assert.equal(relPath({ name: "abc.cbz", webkitRelativePath: "1168000/abc.cbz" }), "1168000/abc.cbz");
  assert.equal(relPath({ name: "abc.cbz", webkitRelativePath: "", relPath: "drop\\x\\abc.cbz" }), "drop/x/abc.cbz");
  assert.equal(relPath({ name: "abc.cbz", webkitRelativePath: "" }), "abc.cbz");
});

test("skipHidden leaves out hidden files and folders", () => {
  assert.equal(skipHidden("a/.DS_Store"), true);
  assert.equal(skipHidden(".git/x"), true);
  assert.equal(skipHidden("a/b.cbz"), false);
});

test("progressLine counts files and size", () => {
  assert.equal(progressLine(312, 1000, 4.2e9, 20e9), "312 of 1,000 sent, 4.2 of 20 GB");
  assert.equal(progressLine(1, 1, 5e5, 5e5), "1 of 1 sent, 0.5 of 0.5 MB");
});

import { fromEntries } from "../../src/loft/web/js/inboxview.js";

test("fromEntries reads a dropped folder in full, past the browser's batches of 100", async () => {
  const file = (name) => ({ isFile: true, name, file: (ok) => ok({ name, size: 1 }) });
  const dir = (name, children) => ({
    isDirectory: true, name,
    createReader: () => { let i = 0; return { readEntries: (ok) => { ok(children.slice(i, i + 100)); i += 100; } }; },
  });
  const kids = Array.from({ length: 150 }, (_, n) => file(`f${n}.cbz`));
  const got = await fromEntries([dir("1168000", [...kids, dir("sub", [file("x.epub")])]), file("loose.pdf")]);
  assert.equal(got.length, 152);
  assert.equal(got[0].relPath, "1168000/f0.cbz");
  assert.ok(got.some((f) => f.relPath === "1168000/f149.cbz"));
  assert.ok(got.some((f) => f.relPath === "1168000/sub/x.epub"));
  assert.equal(got.at(-1).relPath, "loose.pdf");
});
