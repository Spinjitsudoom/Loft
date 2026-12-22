# Updates that look after themselves — design

Approved 2026-12-21; revised 2026-12-22 to follow the owner's standard release-and-update recipe
(from Shelf, named in the global CLAUDE.md). Ships in 0.2.1, with the title-lookup fix already on
master.

## Why

The user wants every part of Loft to keep itself up to date without anyone pressing a button, and a
release to be one tag push. Today every part finds and downloads a new version, then waits for a
person; and a release is a draft that needs the APK attached and publishing by hand.

## Goals

- Every part checks GitHub's `releases/latest` every 6 hours, sending nothing but the request.
- The server installs a downloaded update by itself at a moment nobody is reading.
- The desktop app updates itself on Windows, the AppImage and the .deb; on a Mac it gets the new
  version ready for the person to drag in.
- Loft Lite notices updates while it isn't open and offers them with a notification.
- Pushing a `v*` tag builds every download, the signed APK included, and publishes the release
  only if all of them built.

## Non-goals

- Docker updating itself (Watchtower), Flatpak, and changing which files a release has: the
  download-formats project, next. (The recipe's Flatpak self-update comes with the Flatpak.)
- A Linux `install.sh` for the server: Loft's Linux server is the unpacked .tar.gz, which already
  swaps itself in. Whether that changes is for the formats project.

## Anti-goals

- An update that restarts the server in the middle of someone's reading.
- An update that installs something that isn't a genuine, newer Loft.
- Nagging: one notice per version, never a box that interrupts.
- A source copy (`git` checkout) changing under someone's feet: it never updates at night, and never
  when it has changes of its own.

## Versions

- Versions are `X.Y.Z`; a test build is `X.Y.Z-testN` and counts as older than `X.Y.Z`, so the
  real release replaces it. Server, desktop and Lite all compare this way.
- Loft Lite's version code is `major*10000 + minor*100 + patch` (0.2.1 → 201), worked out from the
  version, not a counter. 201 is above today's 10, so installed copies update.

## Server

- `EVERY` becomes 6 hours (the loop already wakes hourly and checks when due).
- **How it was installed** decides how it updates:
  - Windows setup — runs the downloaded setup silently (as now).
  - Unpacked standalone server (Windows/Linux/Mac archives) — swaps the folder in (as now).
  - **A git checkout** (Loft's source folder has `.git` and `git` is on the PATH) — **new**:
    **Update** in Library settings runs `git pull --ff-only`, only when `git status --porcelain
    --untracked-files=no` is empty (otherwise it says "This copy has changes of its own, so it
    isn't updated. Commit or undo them first."), then `uv sync --frozen --no-dev` into the running
    environment, then restarts in place. It never installs by itself.
  - Docker and anything else — only told a new version is out (as now).
- **Quiet**: nobody has used Loft for 30 minutes. "Used" means any request except the background
  polls an idle open tab makes: `GET /api/notifications`, `GET /api/ping`, `GET /api/status`,
  `GET /api/updates`. Kept in memory; a freshly started server counts its start as the last use.
- **When it installs by itself**: a downloaded update is ready, the new library setting
  `auto_install` is on (and checking is on), it's quiet, and either the server's local clock is
  between 02:00 and 06:00, or three days have passed since the update became ready (`ready_at`).
  Not for git checkouts.
- If an unattended install starts but Loft is still on the old version afterwards, it doesn't try
  again for 20 hours (`auto_tried_at`), so a broken update can't restart-loop.
- The Activity log says "installed Loft 0.2.1 by itself" (kind `loft.update_installed`, no user).
- **Library settings → Updates**: a new switch **Install updates by themselves** (on by default),
  hint "At night, once nobody has read for 30 minutes." Hidden for git checkouts. **Restart to
  update** stays (labelled **Update** for a git checkout).
- The ready notice, switch on: "Loft 0.2.1 is ready: it installs itself tonight, or restart to
  update in Library settings". Switch off: today's text.

## Desktop app

- Checks 15 seconds after starting, then every 6 hours.
- **Windows and .deb, and the AppImage**: electron-updater downloads quietly and installs when Loft
  quits (the .deb asks for the password then, as installing a package does). When it's downloaded,
  one notification per version: "Loft 0.2.1 is ready" / "Click to restart Loft and update now, or
  it updates when you close Loft." Clicking restarts into it. No dialog.
- **Mac** (unsigned, so it can't replace itself): downloads the release's
  `Loft-X.Y.Z-mac-<arch>.dmg` for this Mac (arm64 or x64) to Downloads (via a `.part` file), opens
  it, and notifies "Loft 0.2.1 is downloaded" / "Open it and drag Loft into Applications to replace
  this version." Once per version.
- **Check for updates…** in the menu checks now and says what it found.
- The comparison and asset choice live in `updates-core.js` (no Electron), tested with node.

## Loft Lite (Android)

- **Background check every 6 hours** with a network connection, kept across restarts
  (`JobScheduler`), plus a check when the app comes to the front at most every 6 hours (some phones,
  Xiaomi, seldom run jobs).
- The download and its SHA256SUMS check stay. Before offering it, Android reads the file: it's
  offered only if its package is this app's own, its version name is the release's version, and its
  version code is higher than the installed one.
- **Notification**, once per version: "Loft Lite 0.2.1 is ready. Tap to install." Tapping hands
  the file to Android's installer (`ACTION_VIEW` + the app's file provider, which MIUI accepts);
  Android always asks to confirm. The in-app Install / Later box goes, except as the fallback when
  notifications aren't allowed.
- Android 13+ asks once for permission to show notifications, the first time an update is ready
  while the app is open. Below Android 7, the notification opens the download page.

## Releasing

- `.github/workflows/release.yml`:
  - A **version** job reads the version from `pyproject.toml`, fails when a tag doesn't match it,
    and works out the Android version code.
  - An **android** job builds Loft Lite with `android-lite/build.sh` and signs it with the release
    key, restored from the `ANDROID_KEYSTORE_BASE64` secret (password in
    `ANDROID_KEYSTORE_PASSWORD`). Without the secret (a fork, a trial) it signs with a throwaway key.
  - A tag push **publishes** the release (not a draft) only once every job succeeded, with the
    APK among the files and `SHA256SUMS.txt` covering it.
  - `workflow_dispatch` builds everything and publishes nothing: run it before tagging.
  - `astral-sh/setup-uv` pinned to a full version.
- `packaging/attach-apk.sh` is retired.
- Tagging still needs the owner's explicit "publish".
- The owner approved (2026-12-22) storing the signing key on GitHub as a repository secret; it's
  uploaded once with `gh secret set`, never committed.

## Approaches considered

1. **Follow the owner's recipe, adapted to Loft (chosen).** The owner's global instruction: reuse
   it instead of designing a new one.
2. **Loft's own design from 2026-12-21** (desktop .deb and Mac only told; releases still drafts).
   Replaced by the recipe.
3. **Updates through the Loft server or app stores.** Rejected: ties clients to a server's
   version; stores and signing certificates Loft doesn't have.

## Left to the builder

- Exact names of new functions and Android classes; notification channel name ("Updates").
- How the quiet clock is kept (a middleware is expected).
- Which Android build-tools/JDK the CI job installs, as long as `build.sh` runs unchanged locally.
