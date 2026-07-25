#!/usr/bin/env bash
# dpkg-buildpackage expects debian/ at the repo root; the plan's layout keeps it
# in packaging/. Stage it, build, then clean up.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO"

if [ -e debian ] && [ ! -L debian ]; then
  echo "A real debian/ directory already exists; not touching it." >&2
  exit 1
fi

ln -sfn packaging/debian debian
trap 'rm -f "$REPO/debian"' EXIT

dpkg-buildpackage -us -uc -b
mkdir -p dist
mv -f ../flashgames_*_all.deb dist/ 2>/dev/null || true
echo "Built: $(ls -1 dist/flashgames_*_all.deb 2>/dev/null || echo '(see parent directory)')"
