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
| 5 | **USB Kit** | A downloadable, self-contained kit (AppImage + `.deb` + offline package cache) that you copy onto a USB stick and hand to someone else. |

## Status

**Planning.** No code yet. The full build specification lives in
[`docs/IMPLEMENTATION_PLAN.md`](docs/IMPLEMENTATION_PLAN.md) — that document is
written to be handed directly to Claude Code as the build brief.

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

TBD — proposed MIT for the application code; bundled title metadata under
CC-BY-SA.
