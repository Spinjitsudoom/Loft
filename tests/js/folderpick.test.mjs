// The folder picker's pure parts (src/loft/web/js/folderpick.js).
import { test } from "node:test";
import assert from "node:assert/strict";
import { alreadyNote, childPath } from "../../src/loft/web/js/folderpick.js";

test("alreadyNote spots a books folder, ignoring case on Windows paths and a trailing slash", () => {
  assert.equal(alreadyNote("G:\\Books", ["g:\\books\\"]), "This folder is already in your library.");
  assert.equal(alreadyNote("/srv/books/", ["/srv/books"]), "This folder is already in your library.");
  assert.equal(alreadyNote("/srv/Books", ["/srv/books"]), "");   // Linux paths keep their case
  assert.equal(alreadyNote("/srv/other", ["/srv/books"]), "");
  assert.equal(alreadyNote("", []), "");
});

test("childPath joins with the path's own separator", () => {
  assert.equal(childPath("/srv", "books"), "/srv/books");
  assert.equal(childPath("/", "srv"), "/srv");
  assert.equal(childPath("G:\\", "Comics"), "G:\\Comics");
  assert.equal(childPath("G:\\Comics", "Dell"), "G:\\Comics\\Dell");
});
