// The desktop app's update decisions (desktop/app/updates-core.js), without Electron.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const core = createRequire(import.meta.url)("../../desktop/app/updates-core.js");

test("6 hours between checks, the first after 15 seconds", () => {
  assert.equal(core.EVERY, 6 * 60 * 60 * 1000);
  assert.equal(core.FIRST, 15000);
});

test("test builds come before their release", () => {
  assert.ok(core.newer("0.2.1", "0.2.1-test1"));
  assert.ok(core.newer("0.2.1-test2", "0.2.1-test1"));
  assert.ok(!core.newer("0.2.1-test1", "0.2.1"));
  assert.ok(core.newer("v0.3.0", "0.2.9") && core.newer("0.1.10", "0.1.9"));
  assert.ok(!core.newer("0.2.0", "0.2.0") && !core.newer("nonsense", "0.2.0"));
});

test("the Mac update is this Mac's .dmg", () => {
  const assets = ["Loft-0.2.1-mac-arm64.dmg", "Loft-0.2.1-mac-x64.dmg", "Loft-0.2.1-mac-arm64.dmg.blockmap", "Loft-Setup-0.2.1.exe"]
    .map((name) => ({ name, browser_download_url: `https://x/${name}` }));
  assert.deepEqual(core.macAsset(assets, "arm64"), { name: "Loft-0.2.1-mac-arm64.dmg", url: "https://x/Loft-0.2.1-mac-arm64.dmg" });
  assert.deepEqual(core.macAsset(assets, "x64"), { name: "Loft-0.2.1-mac-x64.dmg", url: "https://x/Loft-0.2.1-mac-x64.dmg" });
  assert.equal(core.macAsset(assets, "ia32"), null);
  assert.equal(core.macAsset(undefined, "arm64"), null);
});

test("which way each system updates", () => {
  assert.equal(core.kind("win32"), "native");
  assert.equal(core.kind("linux"), "native");
  assert.equal(core.kind("darwin"), "mac");
});

test("a Mac opens each new .dmg once, not on every start", () => {
  assert.ok(core.macShouldOpen("0.2.1", undefined, false));
  assert.ok(!core.macShouldOpen("0.2.1", "0.2.1", false));   // opened already, on an earlier start
  assert.ok(core.macShouldOpen("0.2.1", "0.2.1", true));     // Check for updates… asks again
  assert.ok(core.macShouldOpen("0.2.2", "0.2.1", false));
});
