# FlashGames

**Play your classic Windows PC-CDROM games on Linux — without rebooting, without a Windows licence, and without needing to understand Wine.**

FlashGames is a guided desktop app for Ubuntu that turns a shoebox of pre-owned
XP / Vista / 7-era game discs into a working, clickable game shelf. It checks your
machine, installs the compatibility layer for you, analyses each disc, sets up an
isolated Wine environment per game, and gives you a launcher that lights up the
moment you slide a disc into the drive.

## What it does

| # | Feature | Summary |
|---|---------|---------|
| 1 | **Health Check** | Probes CPU, RAM, GPU, OS, optical drive, free space and already-installed tooling; reports pass/warn/fail in plain English. |
| 2 | **One-Click Setup + Disc Doctor** | Installs Wine, winetricks, Lutris and imaging tools with a single authorisation prompt, then walks you disc-by-disc through a compatibility and DRM analysis. Skippable and resumable. |
| 3 | **Game Shelf** | One isolated Wine prefix per game, correct Windows version (XP / Vista / 7) per title, desktop entries, and a tile grid that highlights the matching game when its disc is inserted. |
| 4 | **Disc Vault** | Rip scratched discs to ISO with `ddrescue`, mount and play straight from ISO, and burn images back to blank media. |
| 5 | **USB Kit** | A self-contained kit (`.deb` + optional offline package cache) that you copy onto a USB stick and hand to someone else. |

## Status

**In progress.** The headless core is built and tested; the GTK layer has not been
started. The full build specification lives in
[`docs/IMPLEMENTATION_PLAN.md`](docs/IMPLEMENTATION_PLAN.md), and deliberate
departures from it are recorded in [`docs/DECISIONS.md`](docs/DECISIONS.md).

| Milestone | State |
|---|---|
| **M0** Skeleton, CI, `flashgames --version` | done |
| **M1** Health Check — `flashgames doctor [--json]` | done |
| **M2** Privileged provisioning helper | done; ran end-to-end via pkexec |
| **M3** Disc Doctor — `flashgames scan [--json]` | done; 1 of 7 discs captured |
| **M4** Game Shelf, Wine prefixes, launchers | code done; no game launched yet |
| **M5** Disc Vault — rip, mount, burn | code done; rip and burn unexercised |
| **M6** `.deb` and USB kit | done; no AppImage (see DECISIONS §10) |

Per the plan's sequencing note, every feature gets its CLI path first and the GTK
UI on top, so all of the above is exercisable without a display.

```bash
pipx install --editable .    # or: make dev
flashgames doctor            # what can this machine do?
flashgames scan /media/$USER/GAMEDISC   # what is this disc, and will it play?
flashgames titles            # the bundled compatibility database
flashgames setup             # install what's missing, one password prompt
flashgames install           # set the disc's game up in its own Wine prefix
flashgames shelf             # what's installed
flashgames play <slug>       # launch it
flashgames rip               # copy the disc in the drive to an image
flashgames-gui               # the same thing, with windows
```

### Test shelf

The seed compatibility database covers the seven discs being used to test the app:
*SEGA Mega Drive Classic Collection Vol. 3*, *Doctor Watson: Treasure Island*,
*The Sims 2: University*, *The Sims 2: FastLane Stuff*, *The Sims 3: Supernatural*,
*The Sims 3: Town Life Stuff*, and *Jazz Jackrabbit 2*. An entry stays marked
unverified until it has been checked against the real disc; *The Sims 2: University*
is the first one that has (SafeDisc, confirmed at 99%).

Capturing a disc is one command:

```bash
flashgames scan /media/$USER/<LABEL> --device /dev/sr0 --learn
```

## Target hardware

Primary reference machine: **Dell Latitude E6430** (Ivy Bridge i5/i7, 4–8 GB RAM,
Intel HD 4000, built-in DVD±RW) running **Ubuntu 24.04 LTS**. Everything is
designed to stay comfortable inside that budget — no Electron, no heavyweight VM.

## Licensing posture

FlashGames does **not** bundle, host, or automatically fetch DRM-circumvention
tools. It identifies protection schemes, explains what they mean, and links to
official publisher patches and community documentation so you can decide what to
do. See "Legal and ethical guardrails" in the implementation plan.

## Licence

[MIT](LICENSE) for the application code. Bundled title metadata is intended for
CC-BY-SA once the database is large enough to be worth licensing separately.
