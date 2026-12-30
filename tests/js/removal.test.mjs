// What Save changes does with files marked for deletion (src/loft/web/js/removal.js).
import { test } from "node:test";
import assert from "node:assert/strict";
import { removalPlan } from "../../src/loft/web/js/removal.js";

const book = { title: "Gone", files: [{ id: 1, name: "Gone.epub" }, { id: 2, name: "Gone.pdf" }] };

test("nothing marked, nothing deleted", () => {
  assert.equal(removalPlan(book, new Set()), null);
});

test("one format of several: only that file goes", () => {
  const plan = removalPlan(book, new Set([2]));
  assert.equal(plan.whole, false);
  assert.deepEqual(plan.files, [2]);
  assert.match(plan.confirm, /Gone\.pdf/);
  assert.doesNotMatch(plan.confirm, /Gone\.epub/);
  assert.match(plan.confirm, /for good/);
});

test("every file marked: the whole book goes", () => {
  const plan = removalPlan(book, new Set([1, 2]));
  assert.equal(plan.whole, true);
  assert.match(plan.confirm, /^Delete “Gone”\?/);
  assert.match(plan.confirm, /Gone\.epub and Gone\.pdf/);
  assert.match(plan.confirm, /progress, ratings, shelves and discussion/);
});

test("a kept recording is only taken out of the library", () => {
  const plan = removalPlan({ title: "Heard", files: [], audio: {} }, new Set(), true);
  assert.equal(plan.whole, true);
  assert.match(plan.confirm, /^Remove “Heard” from the library\?/);
  assert.match(plan.confirm, /LibriVox/);
  assert.equal(removalPlan({ title: "Heard", files: [], audio: {} }, new Set(), false), null);
});
