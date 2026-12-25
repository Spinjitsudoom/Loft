// The cover-text add-on's line in Library settings (src/loft/web/js/covertextview.js).
import { test } from "node:test";
import assert from "node:assert/strict";
import { stateLine, actions } from "../../src/loft/web/js/covertextview.js";

test("each state reads as Library settings says it", () => {
  assert.equal(stateLine({ state: "absent" }), "Not installed");
  assert.equal(stateLine({ state: "downloading", done: 40e6, total: 102e6 }), "Downloading… 40 of 102 MB");
  assert.equal(stateLine({ state: "downloading", done: 0, total: 0 }), "Downloading…");
  assert.equal(stateLine({ state: "ready" }), "Ready");
  assert.equal(stateLine({ state: "failed", error: "Connection reset" }), "Couldn’t install: Connection reset.");
  assert.equal(stateLine({ state: "outdated" }), "Needs updating for this version of Loft");
  assert.equal(stateLine({ state: "pip" }), "Install it with: uv pip install 'loft[covertext]'");
  assert.equal(stateLine({ state: "broken", error: "Couldn’t start: ImportError: x" }), "Couldn’t start: ImportError: x.");
  assert.equal(stateLine({ state: "unavailable" }), "Not available for this system yet");
});

test("the buttons that go with each state", () => {
  assert.deepEqual(actions({ state: "failed" }, true), ["retry"]);
  assert.deepEqual(actions({ state: "broken" }, true), ["retry"]);
  assert.deepEqual(actions({ state: "outdated" }, true), ["update"]);
  assert.deepEqual(actions({ state: "ready" }, true), []);
  assert.deepEqual(actions({ state: "ready" }, false), ["remove"]);
  assert.deepEqual(actions({ state: "outdated" }, false), ["remove"]);
  assert.deepEqual(actions({ state: "absent" }, false), []);
  assert.deepEqual(actions({ state: "pip" }, true), []);
});
