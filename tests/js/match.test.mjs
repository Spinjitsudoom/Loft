// Picking a match in Look up details (src/loft/web/js/match.js).
import { test } from "node:test";
import assert from "node:assert/strict";
import { applyMatch, comicHints, creditHTML } from "../../src/loft/web/js/match.js";

const FORM = { title: "T", authors: "Walt Disney", series: "", series_index: "", publisher: "", published: "1939",
  language: "", tags: "", description: "", details_source: "", details_link: "" };
const ISSUE = { title: "Other", authors: ["Chase Craig", "Walt Kelly"], published: "1962-03", series: "Four Color",
  series_index: 1203, publisher: "Dell", description: "Adapted.", source: "Comic Vine",
  link: "https://comicvine.gamespot.com/x/4000-1/" };

test("applyMatch replaces what the match has", () => {
  const v = applyMatch(FORM, ISSUE);
  assert.equal(v.title, "Other");
  assert.equal(v.authors, "Chase Craig, Walt Kelly");
  assert.equal(v.published, "1962-03");
  assert.equal(v.series, "Four Color");
  assert.equal(v.series_index, "1203");
  assert.equal(v.publisher, "Dell");
  assert.equal(v.details_source, "Comic Vine");
  assert.equal(v.details_link, ISSUE.link);
});

test("applyMatch keeps fields the match lacks", () => {
  const v = applyMatch(FORM, { title: "X", authors: [], published: "", source: "Open Library" });
  assert.equal(v.authors, "Walt Disney");
  assert.equal(v.published, "1939");
});

test("applyMatch fills an empty title", () => {
  assert.equal(applyMatch({ ...FORM, title: "" }, ISSUE).title, "Other");
});

test("applyMatch from another source clears the credit", () => {
  const v = applyMatch({ ...FORM, details_source: "Comic Vine", details_link: ISSUE.link }, { title: "X", source: "Open Library" });
  assert.equal(v.details_source, "");
  assert.equal(v.details_link, "");
});

test("applyMatch reads a series from the title when the match has none", () => {
  const v = applyMatch({ ...FORM, title: "#04 Assassin's Creed - Revelations" }, { title: "Revelations", source: "Open Library" });
  assert.equal(v.series, "Assassin's Creed");
  assert.equal(v.series_index, "4");
});

test("creditHTML links to the issue", () => {
  const html = creditHTML({ details_source: "Comic Vine", details_link: ISSUE.link });
  assert.match(html, /href="https:\/\/comicvine\.gamespot\.com\/x\/4000-1\/"/);
  assert.match(html, /Details from Comic Vine/);
  assert.equal(creditHTML({ details_source: "", details_link: "" }), "");
  assert.equal(creditHTML({ details_source: "Comic Vine", details_link: "javascript:alert(1)" }), "");
});

test("comicHints sends what the form says, leaving out what's empty", () => {
  assert.deepEqual(comicHints({ series: "Batman", series_index: 423, published: "1988-09", publisher: "DC" }),
    { series: "Batman", number: "423", year: "1988", month: "9", publisher: "DC" });
  assert.deepEqual(comicHints({ series: "", series_index: null, published: "1962", publisher: "" }), { year: "1962" });
  assert.deepEqual(comicHints({ series: "Saga", series_index: 12.5, published: "", publisher: "" }), { series: "Saga", number: "12.5" });
});

test("applyMatch replaces a hash-named comic's title", () => {
  const v = applyMatch({ ...FORM, title: "6a69fc5ea185a25e6095e77174dbaa1c" }, { ...ISSUE, title: "Uncanny X-Men #142" });
  assert.equal(v.title, "Uncanny X-Men #142");
});

test("applyMatch keeps the title when the match has none", () => {
  assert.equal(applyMatch(FORM, { ...ISSUE, title: "" }).title, "T");
});
