// The parts of keeping the app up to date that don't need Electron (tests/js/desktop-updates.test.mjs).

const EVERY = 6 * 60 * 60 * 1000;   // how often to look for a new release
const FIRST = 15_000;               // the first look, after starting

const VERSION = /^v?(\d+)\.(\d+)\.(\d+)(?:[-.]?(?:test|rc|dev)(\d+))?$/;

/** [major, minor, patch, rank]: a test build ("0.2.1-test1") comes before its release. */
function parse(v) {
  const m = VERSION.exec(String(v || "").trim());
  return m ? [+m[1], +m[2], +m[3], m[4] === undefined ? Infinity : +m[4]] : null;
}

/** Whether version a is newer than b. */
function newer(a, b) {
  const x = parse(a), y = parse(b);
  if (!x || !y) return false;
  for (let i = 0; i < 4; i++) if (x[i] !== y[i]) return x[i] > y[i];
  return false;
}

/** This Mac's .dmg among a GitHub release's files ("Loft-0.2.1-mac-arm64.dmg"), or null. */
function macAsset(assets, arch) {
  const a = (assets || []).find((x) => new RegExp(`^Loft-[^/]+-mac-${arch}\\.dmg$`).test(x?.name || ""));
  return a ? { name: a.name, url: a.browser_download_url } : null;
}

/** "mac": download the .dmg for the person to drag in; "native": electron-updater replaces the app. */
function kind(platform) {
  return platform === "darwin" ? "mac" : "native";
}

/** Whether to open (and announce) the downloaded .dmg: once per version, or when asked. */
function macShouldOpen(latest, opened, manual) {
  return manual || latest !== opened;
}

module.exports = { EVERY, FIRST, newer, macAsset, kind, macShouldOpen };
