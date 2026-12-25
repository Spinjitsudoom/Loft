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
