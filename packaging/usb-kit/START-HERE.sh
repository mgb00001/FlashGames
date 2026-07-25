#!/usr/bin/env bash
#
# FlashGames — the only thing you need to run.
#
# Double-click this, or right-click it and choose "Run as a Program". If neither
# works, see README.txt: FAT32 sticks lose the executable bit, and the fix is one
# line you can paste into a terminal.
#
# This script verifies the kit, checks the machine is a supported Ubuntu/Debian on
# 64-bit Intel or AMD, installs FlashGames from the .deb, and starts it.

set -euo pipefail

KIT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOG="${TMPDIR:-/tmp}/flashgames-install.log"

say() { printf '\n\033[1m%s\033[0m\n' "$*"; }
oops() {
  printf '\n\033[1;31m%s\033[0m\n' "$*" >&2
  printf 'The details are in %s\n' "$LOG" >&2
  printf '\nPress Enter to close this window.\n'
  read -r _ || true
  exit 1
}

exec 3>&1
exec >>"$LOG" 2>&1
say_user() { printf '%s\n' "$*" >&3; }

say_user ""
say_user "  FlashGames"
say_user "  ==========="
say_user ""
say_user "  This will set up FlashGames on this computer."
say_user "  You'll be asked for your password once."
say_user ""

# --- 1. Is this a machine we can install on? -------------------------------- #

if [ "$(uname -s)" != "Linux" ]; then
  say_user "This only works on Linux."
  oops "not Linux"
fi

case "$(uname -m)" in
  x86_64 | amd64) ;;
  *)
    say_user "FlashGames needs a 64-bit Intel or AMD computer."
    say_user "This one reports: $(uname -m)"
    oops "unsupported architecture $(uname -m)"
    ;;
esac

if ! command -v apt-get >/dev/null 2>&1; then
  say_user "This needs Ubuntu, Linux Mint, or another Debian-based system."
  oops "apt-get not found"
fi

# --- 2. Is the kit intact? --------------------------------------------------- #

say_user "  Checking the files on this stick…"

if [ -f "$KIT/SHA256SUMS" ]; then
  if command -v sha256sum >/dev/null 2>&1; then
    if ! (cd "$KIT" && sha256sum --quiet --check SHA256SUMS); then
      say_user ""
      say_user "  Some files on this USB stick are damaged."
      say_user "  Copy the FLASHGAMES folder onto the stick again."
      oops "checksum mismatch"
    fi
  fi
else
  say_user "  (no checksum file — skipping that check)"
fi

DEB="$(find "$KIT" -maxdepth 1 -name 'flashgames_*_all.deb' -print -quit)"
if [ -z "$DEB" ]; then
  say_user "  Couldn't find the FlashGames installer on this stick."
  oops "no .deb found in $KIT"
fi

# --- 3. Install --------------------------------------------------------------- #

say_user "  Installing FlashGames…"
say_user "  A password box will appear — that's Ubuntu asking permission."

if ! pkexec apt-get install -y "$DEB"; then
  # A kit assembled with an offline package cache can install without a network.
  if [ -d "$KIT/packages" ]; then
    say_user "  Trying again using the software on the stick…"
    pkexec apt-get install -y --no-download "$DEB" \
      || oops "apt-get could not install $DEB"
  else
    oops "apt-get could not install $DEB"
  fi
fi

# --- 4. Go ---------------------------------------------------------------------- #

if ! command -v flashgames-gui >/dev/null 2>&1; then
  oops "installed, but flashgames-gui is not on PATH"
fi

say_user ""
say_user "  Done. Starting FlashGames…"
say_user "  You'll find it in your applications from now on."
say_user ""

setsid flashgames-gui --usb-kit "$KIT" >/dev/null 2>&1 &
sleep 2
exit 0
