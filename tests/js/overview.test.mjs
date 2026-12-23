// The Overview at the top of Library settings (src/loft/web/js/overview.js).
import { test } from "node:test";
import assert from "node:assert/strict";
import { duration, weekSentence, overviewHTML } from "../../src/loft/web/js/overview.js";

const zeroDays = Array.from({ length: 14 }, (_, i) => ({ day: `2026-12-${String(10 + i).padStart(2, "0")}`, reading: 0, listening: 0 }));
const figures = (over = {}) => ({
  books: 0, authors: 0, series: 0, people: 0, disk_bytes: 0, checked_out: 0, reading_now: 0,
  total: { reading: 0, listening: 0 }, week: { reading: 0, listening: 0, people: 0 }, days: zeroDays, ...over,
});

test("durations read as hours and minutes", () => {
  assert.equal(duration(23100), "6 hr 25 min");
  assert.equal(duration(2700), "45 min");
  assert.equal(duration(3600), "1 hr");
  assert.equal(duration(0), "0 min");
});

test("the week in a sentence", () => {
  const busy = figures({ total: { reading: 1, listening: 1 }, week: { reading: 23100, listening: 6900, people: 2 },
    checked_out: 2, reading_now: 1 });
  assert.equal(weekSentence(busy), "6 hr 25 min of reading and 1 hr 55 min of listening this week, by 2 people. "
    + "2 books are checked out, and 1 person is reading right now.");
  const quiet = figures({ total: { reading: 1, listening: 0 }, week: { reading: 600, listening: 0, people: 1 } });
  assert.equal(weekSentence(quiet), "10 min of reading this week, by 1 person.");
  assert.equal(weekSentence(figures()), "Reading time is recorded from today.");
});

test("an empty server draws fourteen empty bars", () => {
  const html = overviewHTML(figures());
  assert.equal((html.match(/data-day=/g) || []).length, 14);
  assert.ok(!/NaN|Infinity/.test(html));
});

test("under an hour, the time figure counts minutes, not 0 hours", () => {
  const html = overviewHTML(figures({ total: { reading: 180, listening: 0 } }));
  assert.ok(html.includes("<strong>3 min</strong>"), html);
  assert.ok(overviewHTML(figures({ total: { reading: 7200, listening: 3600 } })).includes("<strong>3</strong><span>hours read"));
});
