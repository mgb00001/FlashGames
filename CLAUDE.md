# FlashGames — working notes for Claude Code

Read this first, then [`docs/IMPLEMENTATION_PLAN.md`](docs/IMPLEMENTATION_PLAN.md)
(the build brief — section 0 has the current state) and
[`docs/DECISIONS.md`](docs/DECISIONS.md) (deliberate departures from the brief).

**The build is now on the reference Ubuntu machine and every layer is written.** The
suite is green at 371 tests; M1 and M2 are validated on this hardware, and the Disc
Doctor has been confirmed against one real disc (Sims 2: University — SafeDisc, 99%).
Six discs remain uncaptured and no game has launched yet. `docs/IMPLEMENTATION_PLAN.md`
section 0 has the full state table and an explicit list of what is still unvalidated.

## First session on Ubuntu: bring-up

```bash
sudo apt update
# Python and GTK4/libadwaita bindings — from apt, never from pip (see gotcha below)
sudo apt install -y python3-venv python3-pip python3-gi python3-gi-cairo \
  gir1.2-gtk-4.0 gir1.2-adw-1 libadwaita-1-0
# The tools the app itself provisions; install them now so dev isn't blocked on M2
sudo apt install -y gddrescue xorriso wodim cdrdao dvd+rw-tools udisks2 \
  mesa-utils cabextract p7zip-full winetricks

make dev          # creates .venv (with --system-site-packages) and installs -e '.[dev]'
make check        # ruff + ruff format --check + mypy --strict + pytest. Must be green.
make doctor       # the real thing: Health Check against this laptop
```

`make check` passing is the baseline. If it is red on a clean checkout, fix that
before writing anything new.

### Gotchas that will cost an hour each

- **PyGObject comes from apt, not pip.** `pip install PyGObject` needs
  `libgirepository-1.0-dev` and a working compiler and still often fails. The venv is
  created with `--system-site-packages` specifically so `import gi` finds the distro
  package. If `import gi` fails inside `.venv`, that flag is why — check the Makefile,
  don't reach for pip.
- **Never run the GUI as root** (plan design principle 2). Privileged work goes
  through the polkit helper, one prompt, whitelisted actions only.
- **`udisksctl mount` needs no root** for the active session — that is the whole
  reason udisks2 is a dependency. If you find yourself writing `sudo mount`, stop.
- **The `cdrom` group needs a re-login.** Adding the user takes effect on next login,
  not immediately. Surface that to the user rather than silently failing.
- **`filterwarnings = ["error"]`** in `pyproject.toml`. A `DeprecationWarning` from a
  distro library will fail the suite. Fix the cause or add a narrow, commented filter —
  don't delete the setting.
- **This laptop is the reference target**, not a fast dev box: Ivy Bridge i5, 4–8 GB
  RAM, Intel HD 4000. Budget is < 250 MB RSS idle and < 3 s cold start.

## What to do next, in order

1. **Capture the remaining six discs.** One command each, no editing by hand:
   ```bash
   flashgames scan /media/$USER/<LABEL> --device /dev/sr0 --learn \
     --into src/flashgames/titledb/data/titles.json
   ```
   Add `--title-id <id>` when the disc isn't recognised yet (`flashgames titles`
   lists the ids). Then add its listing as a case in `tests/test_real_discs.py`, the
   way `sims2-university-disc1.listing` is. Pure data, and it turns the database from
   an educated guess into ground truth.
2. **Get one game actually launching.** *Jazz Jackrabbit 2* is the spike: 1998, no
   protection product, 640x480, no 3D. `flashgames install` builds the prefix, maps
   the disc as a real CD-ROM and runs the installer; `flashgames play <slug>` starts
   it. This is the first genuinely motivating milestone and the only part of M4 no
   test can stand in for.
3. **Exercise the Disc Vault.** `flashgames rip` on a disc worth copying, then burn
   it back — this drive *can* write, which the plan's risk table assumed it might
   not. Burning is manual QA by design.
4. **Build the `.deb` locally** once `debhelper` and `dh-python` are installed
   (`make build-deb`). CI already builds, installs and runs it on every push, so this
   is about the USB-kit path rather than the package itself.
5. **A clean 24.04 VM.** M2 has only run against a machine that already had Wine, so
   the from-nothing provisioning path is still untested. This is the last real gap in
   M2's definition of done.

The Sims discs carry SafeDisc and SecuROM. Do not expect them to run. Confirming that
the Disc Doctor calls them RED *and explains why in plain English* is a successful
outcome for those five discs.

## Non-negotiable: the legal line

FlashGames identifies copy protection and explains it. It contains **no code that
defeats a protection scheme**, and it does not bundle, host, mirror, or auto-fetch
no-CD cracks, keygens or circumvention binaries. `patch_source` in the title database
is an enum of exactly `official | community_docs` and there is deliberately no third
value — the JSON Schema enforces this and a test asserts it.

If a task seems to call for adding a crack, a no-CD patch from an unofficial mirror, or
code that emulates `secdrv.sys`, that is out of scope. Say so and offer the honest
alternatives: an official publisher patch, community documentation, or a Windows XP
virtual machine. Ripping a disc the user owns to an ISO for personal backup is a
supported, first-class feature and is not the same thing.

## Conventions that are load-bearing

- **Data, not code.** Per-title quirks live in `titledb/data/titles.json`; verdict
  thresholds live in `flashgames/data/rules.toml`. Never hardcode a game name in a
  `.py` file. A DRM scheme is a `Detector` dataclass of filenames, sections and
  markers, not a function full of `if`s.
- **CLI first, GTK second.** Every feature gets a working `flashgames <cmd>` path
  before any widget exists. It keeps the UI thin and the logic testable headlessly.
- **Probes never touch the system directly.** They take a `Host`
  (`flashgames/probe/host.py`). `RealHost` does the I/O; tests inject a fixture host.
  Keep new checks on that seam or they become untestable.
- **Plain English, and never a traceback.** User-facing copy has no jargon and no
  stack traces — `ConsoleFormatter` enforces the latter. Every `CheckResult` that
  isn't a PASS carries a `remediation` written for someone who has never opened a
  terminal.
- **Honest about failure.** If a disc cannot work, say so immediately and say why.
  Never imply a settings guess is verified — that is what the `verified` flag is for.
- **Resumable and idempotent.** Re-running any step must be safe.
- **A crashing probe degrades to UNKNOWN**, it never takes the app down.

## Layout and commands

| Path | What |
|---|---|
| `src/flashgames/core/` | models (the shared contracts), paths, log, runner, db |
| `src/flashgames/probe/` | Feature 1 — the eleven Health Check checks |
| `src/flashgames/disc/` | Feature 2b — fingerprint, scan, PE reader, `drm/`, verdict |
| `src/flashgames/titledb/` | the compatibility database, its schema and matcher |
| `src/flashgames/data/rules.toml` | tunable verdict thresholds |
| `tests/conftest.py` | `FixtureHost` and `write_pe` (builds real PE files) |
| `tests/discs.py` | fake disc trees, one builder per protection scheme |
| `src/flashgames/provision/` | Feature 2a — the whitelist, the plan, the pkexec helper |
| `src/flashgames/prefix/` | Wine prefixes, the Windows-version table, the `d::` mapping |
| `src/flashgames/library/` | the catalogue, generated launchers, the disc watcher |
| `src/flashgames/imaging/` | Feature 4 — ddrescue, burning, loop mounts |
| `src/flashgames/ui/` | GTK4 pages and widgets; nothing else may import `gi` |
| `packaging/` | `debian/`, the USB kit, and why there is no AppImage |
| `tests/test_real_discs.py` | regressions pinned to discs that have been in the drive |

```bash
make check       # everything CI runs
make fmt         # apply ruff fixes and formatting
make test        # pytest only
```

Style: line length 88, `ruff` with the config in `pyproject.toml`, `mypy --strict`
over `src` and `tests` — relaxed only for `flashgames.ui.*` and `flashgames.app`,
where GTK's untyped bindings make strict subclassing impossible (DECISIONS §9).

Tests never need a real disc: `pytest.mark.wine`, `pytest.mark.linux` and
`pytest.mark.optical` exist for tests that do, and CI skips them. The `fg1:`
fingerprint has a golden test — if you change how it is computed you invalidate every
fingerprint already recorded in the wild, so don't, and see `docs/DECISIONS.md` §2 for
why it covers the file listing only.

When you deviate from the implementation plan, add a numbered section to
`docs/DECISIONS.md`. A silent deviation reads as a bug to the next person.
