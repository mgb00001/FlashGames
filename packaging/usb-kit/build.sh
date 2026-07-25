#!/usr/bin/env bash
# Assemble the USB kit: the .deb, the launcher scripts, the titles database, and
# optionally an offline apt cache.
#
#   packaging/usb-kit/build.sh [--offline] [--output DIR]
#
# --offline downloads every package FlashGames would install (~1.5-2.5 GB with
# i386 multiarch) so the stick works with no internet at all. Without it the kit
# is a few megabytes and needs a connection during install.

set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
OUT="$REPO/dist/FLASHGAMES"
OFFLINE=0

while [ $# -gt 0 ]; do
  case "$1" in
    --offline) OFFLINE=1 ;;
    --output) shift; OUT="$1" ;;
    *) echo "unknown option: $1" >&2; exit 64 ;;
  esac
  shift
done

rm -rf "$OUT"
mkdir -p "$OUT"

DEB="$(find "$REPO/dist" "$REPO/.." -maxdepth 1 -name 'flashgames_*_all.deb' -print -quit 2>/dev/null || true)"
if [ -z "$DEB" ]; then
  echo "No .deb found. Run 'make build-deb' first." >&2
  exit 1
fi

cp "$DEB" "$OUT/"
cp "$REPO/packaging/usb-kit/START-HERE.sh" "$OUT/"
cp "$REPO/packaging/usb-kit/START-HERE.desktop" "$OUT/"
cp "$REPO/packaging/usb-kit/README.txt" "$OUT/"
cp "$REPO/src/flashgames/titledb/data/titles.json" "$OUT/"
chmod +x "$OUT/START-HERE.sh"

if [ "$OFFLINE" = "1" ]; then
  echo "Downloading the offline package cache (this is large)…"
  mkdir -p "$OUT/packages"
  apt-get install --print-uris -y \
      winehq-stable winetricks lutris gddrescue xorriso wodim cdrdao \
      dvd+rw-tools mesa-utils cabextract p7zip-full 2>/dev/null \
    | grep -oP "(?<=')http[^']+" \
    | xargs -r -n1 -P4 wget -q -P "$OUT/packages/"
  ( cd "$OUT" && dpkg-scanpackages packages /dev/null | gzip -9c > packages/Packages.gz )
fi

( cd "$OUT" && find . -type f ! -name SHA256SUMS -print0 \
    | sort -z | xargs -0 sha256sum > SHA256SUMS )

echo
echo "USB kit assembled at: $OUT"
echo "Copy that whole folder to the root of an exFAT-formatted USB stick."
du -sh "$OUT"
