#!/usr/bin/env bash
# Install (or repair) the Loft server on Linux, keep it running in the background and start it
# with the computer. Run it again any time; your library, accounts and settings are kept. Loft
# updates itself after that (Library settings, Updates).
#
#   curl -fsSL https://raw.githubusercontent.com/Spinjitsudoom/Loft/master/install.sh | bash
#
# Options (after `bash -s --` when piping):  --uninstall   remove Loft (keeps your library data)
# Environment:  LOFT_SOURCE=<loft-server-…-linux-x64.tar.gz>   install that file, not the latest release
#               LOFT_PORT=4545                                    the port (kept when run again)
set -euo pipefail

REPO="Spinjitsudoom/Loft"
USER="${USER:-$(id -un)}"

say() { printf '\033[1m%s\033[0m\n' "$*"; }
fail() { printf '\033[31m%s\033[0m\n' "$*" >&2; exit 1; }

# ---------- where things go ----------
# As root: /opt/loft and /var/lib/loft. As anyone else: in your home folder, where Loft can update
# itself without asking for a password.
if [ "$(id -u)" = 0 ]; then
  PARENT=/opt/loft; DATA=/var/lib/loft
else
  PARENT="$HOME/.local/opt/loft"; DATA="$HOME/.local/share/loft"
fi
APP="$PARENT/loft-server"
SYSTEM_UNIT=/etc/systemd/system/loft.service
USER_UNIT="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/loft.service"

SUDO=""
as_root() { if [ "$(id -u)" = 0 ]; then "$@"; else sudo "$@"; fi; }
can_be_root() {
  [ "$(id -u)" = 0 ] && return 0
  command -v sudo >/dev/null || return 1
  [ -n "$SUDO" ] && return 0
  if ! sudo -n true 2>/dev/null; then
    (exec </dev/tty) 2>/dev/null || return 1   # no terminal to type a password in
    say "Loft's background service needs your password once (sudo)…"
    sudo true </dev/tty || return 1
  fi
  SUDO=yes
}
user_systemd() { systemctl --user show-environment >/dev/null 2>&1; }

stop_loft() {
  if [ -f "$SYSTEM_UNIT" ]; then as_root systemctl stop loft.service 2>/dev/null || true; fi
  if [ -f "$USER_UNIT" ]; then systemctl --user stop loft.service 2>/dev/null || true; fi
}

if [ "${1:-}" = "--uninstall" ]; then
  if [ -f "$SYSTEM_UNIT" ] && can_be_root; then
    as_root systemctl disable --now loft.service 2>/dev/null || true
    as_root rm -f "$SYSTEM_UNIT"; as_root systemctl daemon-reload
  fi
  if [ -f "$USER_UNIT" ]; then
    systemctl --user disable --now loft.service 2>/dev/null || true
    rm -f "$USER_UNIT"; systemctl --user daemon-reload 2>/dev/null || true
  fi
  rm -rf "$PARENT"
  say "Loft is uninstalled. Your library data is still in $DATA: delete it to remove everything."
  exit 0
fi

# ---------- can this computer run it? ----------
[ "$(uname -s)" = Linux ] || fail "This installer is for Linux. On Windows and macOS, download Loft from https://github.com/$REPO/releases/latest"
case "$(uname -m)" in
  x86_64|amd64) ;;
  *) fail "Loft's Linux server is built for 64-bit PCs (x86_64), and this is $(uname -m). Use Docker instead (it runs on Raspberry Pi and other ARM boards): https://github.com/$REPO/blob/master/docs/docker.md" ;;
esac
glibc="$(ldd --version 2>&1 | head -1 | grep -oE '[0-9]+\.[0-9]+$' || true)"
if [ -z "$glibc" ] || [ "$(printf '%s\n2.35\n' "$glibc" | sort -V | head -1)" != 2.35 ]; then
  fail "Loft's Linux server needs a newer system (glibc 2.35 or later: Ubuntu 22.04, Debian 12, Fedora 36 or newer). Use Docker instead: https://github.com/$REPO/blob/master/docs/docker.md"
fi
command -v systemctl >/dev/null || fail "This installer keeps Loft running with systemd, which this system doesn't have. Download the server from https://github.com/$REPO/releases/latest and start loft-server yourself."
for tool in curl tar sha256sum; do command -v "$tool" >/dev/null || fail "Loft's installer needs $tool. Install it, then run this again."; done

# ---------- the port ----------
PORT="${LOFT_PORT:-}"
for unit in "$SYSTEM_UNIT" "$USER_UNIT"; do
  if [ -z "$PORT" ] && [ -f "$unit" ]; then
    PORT="$(sed -n 's/^Environment=LOFT_PORT=\([0-9]*\).*/\1/p' "$unit" | head -1)"
  fi
done
PORT="${PORT:-4545}"
case "$PORT" in ''|*[!0-9]*) fail "LOFT_PORT must be a number, like 4545." ;; esac

# ---------- download ----------
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
if [ -n "${LOFT_SOURCE:-}" ]; then
  [ -f "$LOFT_SOURCE" ] || fail "There's no file at $LOFT_SOURCE."
  say "Installing Loft from $LOFT_SOURCE…"
  cp "$LOFT_SOURCE" "$TMP/loft.tar.gz"
else
  TAG="$(curl -fsSL --retry 3 "https://api.github.com/repos/$REPO/releases/latest" 2>/dev/null \
         | sed -n 's/.*"tag_name": *"\([^"]*\)".*/\1/p' | head -1 || true)"
  if [ -z "$TAG" ]; then  # GitHub's API limits how often one address may ask: the page says it too
    TAG="$(curl -fsSI --retry 3 "https://github.com/$REPO/releases/latest" 2>/dev/null \
           | sed -n 's#^[Ll]ocation: .*/tag/\([^[:space:]]*\).*#\1#p' | head -1 || true)"
  fi
  [ -n "$TAG" ] || fail "Couldn't find Loft's latest release. Check this computer can reach github.com, then run this again."
  FILE="loft-server-${TAG#v}-linux-x64.tar.gz"
  say "Downloading Loft ${TAG#v}…"
  base="https://github.com/$REPO/releases/download/$TAG"
  curl -fsSL --retry 3 --retry-delay 2 -o "$TMP/loft.tar.gz" "$base/$FILE" \
    || fail "Couldn't download $FILE from GitHub. Check this computer can reach github.com, then run this again."
  curl -fsSL --retry 3 -o "$TMP/SHA256SUMS.txt" "$base/SHA256SUMS.txt" \
    || fail "Couldn't download the release's checksums from GitHub: run this again."
  want="$(awk -v f="$FILE" '$2 == f || $2 == "*"f {print $1}' "$TMP/SHA256SUMS.txt")"
  got="$(sha256sum "$TMP/loft.tar.gz" | awk '{print $1}')"
  [ -n "$want" ] && [ "$want" = "$got" ] || fail "The download of Loft was damaged (its checksum doesn't match): run this again."
fi
mkdir -p "$TMP/x"
tar -xzf "$TMP/loft.tar.gz" -C "$TMP/x" || fail "The download of Loft was damaged: run this again."
[ -x "$TMP/x/loft-server/loft-server" ] || fail "That file doesn't look like Loft's Linux server."
VERSION="$(printf '%s' "${LOFT_SOURCE:-$FILE}" | sed -n 's/.*loft-server-\(.*\)-linux-x64\.tar\.gz$/\1/p')"

# ---------- how it keeps running ----------
# A system service (it starts at boot, whoever is logged in) when we may use sudo; otherwise
# your own user service, kept running after you log out where the system allows that.
if can_be_root; then KIND=system
elif user_systemd; then KIND=user
else fail "Loft's installer needs sudo, or a systemd user session, to keep Loft running. Log in to this computer directly (or over ssh) as yourself, then run this again."
fi

# ---------- put it in place ----------
stop_loft
if [ -n "$(ss -Hltn "sport = :$PORT" 2>/dev/null || true)" ]; then
  fail "Something else is already using port $PORT on this computer. Stop it, or choose another port: LOFT_PORT=4546 bash install.sh"
fi
mkdir -p "$PARENT"
if [ -f "$APP/config.toml" ]; then cp -p "$APP/config.toml" "$TMP/x/loft-server/config.toml"; fi
rm -rf "$APP.previous" "$PARENT"/.loft-server.update-* "$APP"
mv "$TMP/x/loft-server" "$APP"
mkdir -p "$DATA"

unit_text() {  # $1: system or user
  cat <<EOF
[Unit]
Description=Loft, the ebook library server
After=network-online.target
Wants=network-online.target

[Service]
ExecStart=$APP/loft-server
WorkingDirectory=$APP
Environment=LOFT_DATA_DIR=$DATA
Environment=LOFT_PORT=$PORT
$( [ "$1" = system ] && [ "$(id -u)" != 0 ] && printf 'User=%s\nGroup=%s\n' "$USER" "$(id -gn)" )
Restart=on-failure
RestartSec=5

[Install]
WantedBy=$( [ "$1" = system ] && echo multi-user.target || echo default.target )
EOF
}
if [ "$KIND" = system ]; then
  if [ -f "$USER_UNIT" ]; then systemctl --user disable loft.service 2>/dev/null || true; rm -f "$USER_UNIT"; fi
  unit_text system | as_root tee "$SYSTEM_UNIT" >/dev/null
  as_root systemctl daemon-reload
  as_root systemctl enable loft.service >/dev/null 2>&1
  as_root systemctl restart loft.service
  logs="sudo journalctl -u loft"
  if [ "$(id -u)" = 0 ]; then logs="journalctl -u loft"; fi
  running="Loft runs in the background and starts with the computer."
else
  mkdir -p "$(dirname "$USER_UNIT")"
  unit_text user > "$USER_UNIT"
  systemctl --user daemon-reload
  systemctl --user enable loft.service >/dev/null 2>&1
  systemctl --user restart loft.service
  logs="journalctl --user -u loft"
  if loginctl enable-linger "$USER" 2>/dev/null; then
    running="Loft runs in the background and starts with the computer."
  else
    running="Loft runs in the background while you're logged in. To keep it running after you log out and start it with the computer: sudo loginctl enable-linger $USER"
  fi
fi

# ---------- is it up? ----------
up=""
for _ in $(seq 1 30); do
  if grep -q '"loft"' <<<"$(curl -fsS "http://127.0.0.1:$PORT/api/ping" 2>/dev/null || true)"; then up=1; break; fi
  sleep 1
done
[ -n "$up" ] || fail "Loft was installed but didn't start. See what it said with: $logs"

ip="$(hostname -I 2>/dev/null | awk '{print $1}' || true)"
echo
say "Loft ${VERSION:-} is installed."
echo "  Open it:            http://localhost:$PORT"
[ -n "$ip" ] && echo "  On other devices:   http://$ip:$PORT"
echo "  $running"
echo "  What it says:       $logs"
echo "  Loft's data:        $DATA"
echo
echo "The first person to open it makes the admin account, then chooses the books folder in"
echo "Library settings. Loft updates itself from then on (Library settings, Updates)."
if ! command -v unar >/dev/null && ! command -v unrar >/dev/null && ! command -v 7z >/dev/null && ! command -v bsdtar >/dev/null; then
  hint="unar"; command -v apt-get >/dev/null && hint="sudo apt install unar"
  command -v dnf >/dev/null && hint="sudo dnf install unar"
  echo "For CBR comics, install a RAR tool: $hint"
fi
if [ "$KIND" = system ] && command -v ufw >/dev/null && grep -q "Status: active" <<<"$(as_root ufw status 2>/dev/null || true)"; then
  echo "This computer's firewall (ufw) is on: to reach Loft from other devices, run  sudo ufw allow $PORT/tcp"
fi
