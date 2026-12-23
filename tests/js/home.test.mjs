// The home page's rows (src/loft/web/js/homerows.js).
import { test } from "node:test";
import assert from "node:assert/strict";
import { homeRowsHTML } from "../../src/loft/web/js/homerows.js";

const card = (id, extra = {}) => ({ id, title: `Book ${id}`, authors: ["A"], series: "", series_index: null,
  has_cover: false, color: null, cover_v: 1, audio: false, ...extra });
const recent = { kind: "recent", title: "Recently added", books: Array.from({ length: 12 }, (_, i) => card(i + 1)) };
const pick = { kind: "pick", title: "From your shelves today", picks: [card(50, { why: "On your Want to read shelf" }), card(51, { why: "x" })] };
const cont = { kind: "continue", title: "Continue reading", books: [card(60), card(61)] };
const count = (html, re) => (html.match(re) || []).length;

test("the pick and Recently added share a band, with the five newest", () => {
  const html = homeRowsHTML([pick, recent]);
  assert.equal(count(html, /class="daily-band"/g), 1);
  assert.equal(count(html, /class="shelf-item"/g), 5);
  assert.ok(html.includes("On your Want to read shelf"));
});

test("apart, Recently added shows all twelve", () => {
  const html = homeRowsHTML([pick, cont, recent]);
  assert.equal(count(html, /class="daily-band"/g), 0);
  assert.equal(count(html, /class="shelf-item"/g), 12 + 2);
  assert.equal(count(homeRowsHTML([recent]), /class="shelf-item"/g), 12);
});

test("series come as tiles with a link to them all", () => {
  const series = { kind: "series", title: "Your series", total: 8, tiles: [
    { title: "Saga", kind: "series", value: "Saga", count: 3, covers: [card(1), card(2), card(3)] }] };
  const html = homeRowsHTML([series]);
  assert.ok(html.includes("#/all?kind=series&value=Saga"));
  assert.ok(html.includes("All 8 series"));
  assert.ok(html.includes("3 books"));
});

test("the pick's classes don't clash with the stacks' filter buttons (.pick)", () => {
  assert.ok(!/class="pick[" ]/.test(homeRowsHTML([pick, recent])));
});
