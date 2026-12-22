// Keeping the app itself up to date, from Loft's releases on GitHub, without anyone pressing a button.
//
// It looks 15 seconds after starting and then every 6 hours; nothing about the library is sent.
// - Windows setup, AppImage, .deb (and .rpm): electron-updater downloads the new version quietly
//   and installs it when Loft is closed (a .deb asks for the password then, as installing a package
//   does). A notification says it's ready; clicking it restarts into the new version now.
// - Mac: the app isn't signed with an Apple developer account, so macOS won't let it replace
//   itself. It downloads the new .dmg for this Mac to Downloads, opens it and says so: drag Loft
//   into Applications to replace this version. (A file the app downloads itself isn't quarantined
//   the way a browser download is, so it opens without the "unidentified developer" block.)

const { app, dialog, net, Notification, shell } = require("electron");
const fs = require("node:fs");
const path = require("node:path");
const { EVERY, FIRST, newer, macAsset, kind, macShouldOpen } = require("./updates-core");

const LATEST = "https://api.github.com/repos/Spinjitsudoom/Loft/releases/latest";

function notify(title, body, onClick) {
  if (!Notification.isSupported()) return;
  const n = new Notification({ title, body, silent: true });
  if (onClick) n.on("click", onClick);
  n.show();
}

function say(win, message, type = "info") {
  dialog.showMessageBox(win(), { type, message });
}

/** Start checking. `win()` gives the window to answer "Check for updates…" in; `settings` reads and
 *  writes saved choices (the Mac remembers which .dmg it already opened). */
function startUpdates(win, settings) {
  if (!app.isPackaged) return { checkNow: () => {} };
  return kind(process.platform) === "mac" ? onMac(win, settings) : native(win);
}

/** Windows, AppImage, .deb: electron-updater, from the release's latest*.yml. */
function native(win) {
  const { autoUpdater } = require("electron-updater");
  autoUpdater.autoDownload = true;
  autoUpdater.autoInstallOnAppQuit = true;
  autoUpdater.logger = null;
  let ready = "";
  let manual = false;

  autoUpdater.on("update-downloaded", (info) => {
    if (manual) say(win, `Loft ${info.version} installs when you close Loft.`);
    manual = false;
    if (ready === info.version) return;
    ready = info.version;
    notify(`Loft ${info.version} is ready`, "Click to restart Loft and update now, or it updates when you close Loft.",
      () => setImmediate(() => autoUpdater.quitAndInstall(true, true)));  // quietly, then open Loft again
  });
  autoUpdater.on("update-not-available", () => {
    if (manual) say(win, `Loft ${app.getVersion()} is the newest version.`);
    manual = false;
  });
  autoUpdater.on("error", (e) => {
    if (manual) say(win, "Loft couldn’t check for a new version.", "warning");
    manual = false;
    console.warn("Update check failed:", e?.message || e);
  });

  const check = () => autoUpdater.checkForUpdates().catch(() => {});
  setTimeout(check, FIRST);
  setInterval(check, EVERY);
  return {
    checkNow: () => {
      if (ready) return say(win, `Loft ${ready} installs when you close Loft.`);
      manual = true;
      check();
    },
  };
}

/** Mac: download the new .dmg to Downloads and open it, for the person to drag into Applications. */
function onMac(win, settings) {
  let busy = false;
  async function check(manual = false) {
    if (busy) return;
    busy = true;
    try {
      const res = await net.fetch(LATEST, { headers: { Accept: "application/vnd.github+json" }, signal: AbortSignal.timeout(15_000) });
      const release = res.ok ? await res.json() : null;
      if (!release || release.draft || release.prerelease) {
        if (manual) say(win, "Loft couldn’t check for a new version.", "warning");
        return;
      }
      const latest = String(release.tag_name || "").replace(/^v/, "");
      if (!newer(latest, app.getVersion())) {
        if (manual) say(win, `Loft ${app.getVersion()} is the newest version.`);
        return;
      }
      const asset = macAsset(release.assets, process.arch);
      if (!asset) return;
      const file = path.join(app.getPath("downloads"), asset.name);
      if (!fs.existsSync(file)) {
        const data = await net.fetch(asset.url);
        if (!data.ok) return;
        fs.writeFileSync(`${file}.part`, Buffer.from(await data.arrayBuffer()));
        fs.renameSync(`${file}.part`, file);
      }
      if (!macShouldOpen(latest, settings.read().openedUpdate, manual)) return;
      settings.write({ openedUpdate: latest });
      const open = () => shell.openPath(file);
      notify(`Loft ${latest} is downloaded`, "Open it and drag Loft into Applications to replace this version.", open);
      open();
    } catch (e) {
      if (manual) say(win, "Loft couldn’t check for a new version.", "warning");
      console.warn("Mac update failed:", e?.message || e);
    } finally {
      busy = false;
    }
  }
  setTimeout(() => check(), FIRST);
  setInterval(() => check(), EVERY);
  return { checkNow: () => check(true) };
}

module.exports = { startUpdates, newer };
