# FlashGames — working notes for Claude Code

Read this first, then [`docs/IMPLEMENTATION_PLAN.md`](docs/IMPLEMENTATION_PLAN.md)
(the build brief — section 0 has the current state) and
[`docs/DECISIONS.md`](docs/DECISIONS.md) (deliberate departures from the brief).

**Everything so far was built on a Windows machine with no Linux available.** The
headless core is therefore complete and fully tested, but *nothing has ever run
against a real disc, a real Wine prefix, or a real optical drive*. That is what this
machine is for. Treat every verdict the code currently produces as unvalidated until
a real disc confirms it.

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

1. **Verify M1 for real.** `make doctor` on this machine. Every check should report
   truthfully: the drive's actual write capability from `/proc/sys/dev/cdrom/info`,
   real OpenGL from `glxinfo -B`, real free space. Any check that lies or crashes is
   the first bug to fix. `flashgames doctor --json` is the support-bundle format.
2. **Capture the seven real discs.** For each disc on the shelf:
   `flashgames scan /media/$USER/<LABEL> --device /dev/sr0 --json > /tmp/<slug>.json`,
   then copy the `fingerprint` and `volume_label` into that title's `match` block in
   `src/flashgames/titledb/data/titles.json`, correct the `drm` block to whatever was
   actually detected, set `"drm": {"confirmed": true}`, and flip `"verified": true`.
   This is cheap, it is pure data, and it is what turns the database from a guess into
   something useful. Do it before writing new features.
3. **Then follow the plan's milestones**: M2 (polkit provisioning helper), M4 (prefixes
   and the Shelf), M5 (imaging), M6 (packaging). A defensible detour: spike M4 on
   *Jazz Jackrabbit 2* alone — 1998, no protection product, 640x480, no 3D — to get one
   game actually launching early. It is the most likely of the seven to work first
   time, and a working game validates the prefix/dosdevices path end to end.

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

```bash
make check       # everything CI runs
make fmt         # apply ruff fixes and formatting
make test        # pytest only
```

Style: line length 88, `ruff` with the config in `pyproject.toml`, `mypy --strict`
over `src` and `tests`. Not yet written and expected: `provision/`, `prefix/`,
`library/`, `imaging/`, `ui/`, `packaging/` — the plan specifies all of them.

Tests never need a real disc: `pytest.mark.wine`, `pytest.mark.linux` and
`pytest.mark.optical` exist for tests that do, and CI skips them. The `fg1:`
fingerprint has a golden test — if you change how it is computed you invalidate every
fingerprint already recorded in the wild, so don't, and see `docs/DECISIONS.md` §2 for
why it covers the file listing only.

When you deviate from the implementation plan, add a numbered section to
`docs/DECISIONS.md`. A silent deviation reads as a bug to the next person.
