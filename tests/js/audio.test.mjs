import { test } from "node:test";
import assert from "node:assert/strict";
import { SLEEP, afterChapter, bookFraction, clock, leftText, lengthText, listeningKey, nextSpeed, placeAfter, placeKeeper } from "../../src/loft/web/js/audio.js";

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


test("a place loaded from the server is not saved back", () => {
  const keep = placeKeeper();
  assert.equal(keep.dirty, false);
  assert.equal(keep.take(), null);          // nothing to save: a tab switch sends nothing
});

test("a place changed here is saved once, dated when it changed", () => {
  const keep = placeKeeper();
  keep.change(1_700_000_000_000);
  keep.change(1_700_000_005_000);
  assert.equal(keep.dirty, true);
  assert.equal(keep.take(), 1_700_000_005);  // seconds, as the server's "at"
  assert.equal(keep.take(), null);
  keep.change(1_700_000_009_000);
  keep.loaded();                             // the server's place replaced it
  assert.equal(keep.take(), null);
});

test("each person's last audiobook is kept apart on a shared device", () => {
  assert.notEqual(listeningKey(1), listeningKey(2));
  assert.equal(listeningKey(7), listeningKey(7));
});

test("the end of a chapter: on to the next, or stop there for the sleep timer", () => {
  assert.deepEqual(afterChapter(0, 3, false), { track: 1, play: true });
  assert.deepEqual(afterChapter(0, 3, true), { track: 1, play: false });   // ready at the next, not replaying this
  assert.deepEqual(afterChapter(2, 3, false), { track: 2, play: false, end: true });
  assert.deepEqual(afterChapter(2, 3, true), { track: 2, play: false, end: true });
});
