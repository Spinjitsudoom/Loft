import { test } from "node:test";
import assert from "node:assert/strict";
import { SLEEP, bookFraction, clock, leftText, lengthText, nextSpeed, placeAfter } from "../../src/loft/web/js/audio.js";

const tracks = [{ seconds: 100 }, { seconds: 200 }, { seconds: 300 }];

test("clock reads like a player's", () => {
  assert.equal(clock(0), "0:00");
  assert.equal(clock(75), "1:15");
  assert.equal(clock(3725), "1:02:05");
  assert.equal(clock(-3), "0:00");
  assert.equal(clock(NaN), "0:00");
});

test("lengths are said in hours and minutes", () => {
  assert.equal(lengthText(32892), "9 h 08");
  assert.equal(lengthText(3120), "52 min");
  assert.equal(lengthText(30), "1 min");
  assert.equal(lengthText(3600), "1 h 00");
});

test("how far through the whole book", () => {
  assert.equal(bookFraction(tracks, 1, 50), 150 / 600);
  assert.equal(bookFraction(tracks, 0, 0), 0);
  assert.equal(bookFraction(tracks, 2, 300), 1);
  assert.equal(bookFraction([], 0, 0), 0);
});

test("what's left", () => {
  const audio = { seconds: 600, tracks };
  assert.equal(leftText(audio, null), "10 min");
  assert.equal(leftText(audio, { track: 1, seconds: 50, finished: false }), "8 min left");
  assert.equal(leftText(audio, { track: 2, seconds: 300, finished: true }), "Finished");
});

test("speed cycles through the choices and back", () => {
  assert.equal(nextSpeed(1), 1.25);
  assert.equal(nextSpeed(2), 0.75);
  assert.equal(nextSpeed(0.75), 1);
  assert.equal(nextSpeed(1.1), 1);   // one not on the list starts again
});

test("skipping moves across chapter ends", () => {
  assert.deepEqual(placeAfter(tracks, 1, 190, 30), { track: 2, seconds: 20 });
  assert.deepEqual(placeAfter(tracks, 1, 10, -15), { track: 0, seconds: 95 });
  assert.deepEqual(placeAfter(tracks, 0, 5, -15), { track: 0, seconds: 0 });
  assert.deepEqual(placeAfter(tracks, 2, 290, 30), { track: 2, seconds: 300 });
});

test("the sleep timer's choices", () => {
  assert.deepEqual(SLEEP, [15, 30, 60, "chapter"]);
});
