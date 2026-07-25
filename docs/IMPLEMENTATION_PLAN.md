# FlashGames — Implementation Plan

> **Audience:** Claude Code (or any engineer) building this from scratch.
> **Reference target:** Dell Latitude E6430, Ubuntu 24.04 LTS, GNOME/Wayland,
> built-in DVD±RW, 4–8 GB RAM, Intel HD 4000.
> **Goal:** a non-technical person can plug in a USB stick, double-click one
> thing, and be playing a 2004 CD-ROM game twenty minutes later.

---

## 0. Current state — read this before starting

This section is the only part of the document that changes as the build progresses;
everything below it is the original specification and remains authoritative.
Operational notes for working in the repo are in [`../CLAUDE.md`](../CLAUDE.md), and
deliberate departures from this plan are recorded in [`DECISIONS.md`](DECISIONS.md).

**The build has now moved to the reference Ubuntu machine.** Every layer is written
and the suite is green at 371 tests. M1 and M2 are validated on the real hardware,
and the Disc Doctor has been confirmed against one real disc. What remains
unvalidated is listed explicitly below — it is all work that needs physical media or
a second machine, not code.

| Milestone | State | Notes |
|---|---|---|
| **M0** Skeleton | **done** | `pyproject.toml`, `Makefile`, MIT `LICENSE`, CI green, `flashgames --version` |
| **M1** Health Check | **done, validated on the E6430** | 11 checks all truthful; 0.64 s, 89 MB RSS — inside the 3 s / 250 MB budget |
| **M2** Provisioning helper | **done, ran end-to-end via pkexec** | `provision/`, whitelist-validated plans, NDJSON progress, idempotent re-runs |
| **M3** Disc Doctor | **done; 1 of 7 discs captured** | SafeDisc confirmed at 99% on a real Sims 2: University disc |
| **M4** Game Shelf | **code done; no game installed yet** | `prefix/`, `library/`, `ui/`; the `d::` CD-ROM mapping is verified on real hardware |
| **M5** Disc Vault | **code done; rip and burn unexercised** | `imaging/`; the drive's write capability is read correctly |
| **M6** Packaging | **done, bar a real `.deb` build** | `packaging/debian/`, USB kit, `release.yml`. No AppImage — see DECISIONS §10 |
| **M7** Polish | **done** | `USER_GUIDE.md`, `TROUBLESHOOTING.md`, accessibility pass |

### What is still unvalidated, and why

| Gap | Blocked on |
|---|---|
| Six of the seven discs uncaptured | Physical discs, one at a time. `flashgames scan --learn` makes each one a single command. |
| No game has actually launched | Needs a disc that isn't SafeDisc — Jazz Jackrabbit 2 is the recommended spike (§13 step 4). |
| Rip and burn never run | Needs a disc worth copying and a blank. The drive *can* write (confirmed). |
| `.deb` never built | `debhelper` and `dh-python` are not installed on this machine. CI builds and installs it on every push. |
| Offline USB-kit mode | Needs a kit assembled with `--offline` and a machine with no network. |
| A clean 24.04 VM | M2 ran against this machine, which already had Wine. The from-nothing path is still untested. |

### What exists

- `core/` — `models.py` (the `CheckResult` / `DiscScan` / `DiscReport` contracts every
  other layer speaks), `paths.py`, `log.py` (rotating, username-redacting), `runner.py`
  (sync + async subprocess, plus the `ProgressEvent` NDJSON protocol from §4.1),
  `db.py` (the §5.5 schema with an append-only migration list).
- `provision/` — `actions.py` (the whitelist: an enum of seven actions, an allowed
  package set, and constrained fields — no action can carry a command), `plan.py`,
  `steps/`, `helper.py` (the pkexec side), `invoke.py` (the GUI side; the plan goes
  over stdin, never argv).
- `prefix/` — `manager.py`, `winecfg.py` (the canonical Windows-version registry
  table), `tricks.py`, `dosdevices.py` (the `d::` mapping from §5.1).
- `library/` — `catalog.py`, `launcher.py` (`launch.sh` + `.desktop`), `watcher.py`
  (udisks2 with a polling fallback), `installer.py`.
- `imaging/` — `rip.py` (two-pass ddrescue, resumable), `burn.py` (gated on the
  drive's real write capability), `isomount.py` (loop devices, with orphan cleanup).
- `ui/` — `app.py`, `window.py`, seven pages, `widgets.py`, `style.css`.
- `support.py` — the §9 diagnostics bundle, username redacted throughout.
- `probe/` — all eleven checks and the `report.py` aggregator, behind a `Host` seam
  (§5 of `DECISIONS.md`) so the layer is testable without Linux.
- `disc/` — `fingerprint.py` (`fg1:` digest + ISO9660 PVD parsing), `scan.py`,
  `pe.py` (self-contained PE reader, §1 of `DECISIONS.md`), `drm/` (SafeDisc, SecuROM,
  StarForce, LaserLock, TAGES, CD-Cops, SafeCast, plain disc check), `verdict.py`
  driven by `data/rules.toml`.
- `titledb/` — JSON-Schema-validated loader, fingerprint → files → label → fuzzy-name
  matcher, and a seed database of the test shelf.
- `tests/` — 371 tests. `FixtureHost` replays recorded probe output; `write_pe()`
  builds genuinely valid PE files so the detectors parse real headers; `tests/discs.py`
  builds a fake disc tree per scheme; `test_real_discs.py` pins the fingerprint and
  detection of a disc that has actually been in the drive. No real disc is needed to
  run any of it, in CI or locally.
- `.github/workflows/ci.yml` — ruff, `ruff format --check`, `mypy --strict`, pytest
  under xvfb with `G_DEBUG=fatal-criticals`, an assertion that the helper refuses a
  plan outside its whitelist, then a real `.deb` build which is installed and run.
  `release.yml` publishes the `.deb`, the USB kit and `SHA256SUMS` on a `v*` tag.

### The test shelf

Seven real discs are available for validation, and the seed database covers all of
them plus the two Sims base games they depend on:

| Disc | Expected protection | Note |
|---|---|---|
| Jazz Jackrabbit 2 (1998) | none | Best first target: 2D, 640x480, no protection product |
| SEGA Mega Drive Classic Collection Vol. 3 (2010) | unknown | Emulator wrapper, trivial graphics demands |
| Doctor Watson: Treasure Island (2011) | unknown, likely none | Budget title, fixed 1024x768 |
| The Sims 2: University (2005) | **SafeDisc, confirmed** | Captured 2026-07-25: `Sims2EP1_1`, `fg1:2f20d369…`, SafeDisc at 99%. Disc 1 of 2. |
| The Sims 2: FastLane Stuff (2007) | SafeDisc | Add-on → installs into `the-sims-2` prefix |
| The Sims 3: Supernatural (2012) | SecuROM | Add-on → installs into `the-sims-3` prefix |
| The Sims 3: Town Life Stuff (2011) | SecuROM | Add-on → installs into `the-sims-3` prefix |

Five of the seven are add-ons, which required extending §5.6 with `requires_base` and
`prefix_group` — see §4 of `DECISIONS.md`. Seed entries start `"verified": false` with
an empty `patches` array and no volume labels, because a patch checksum cannot be
guessed and a wrong volume label would mis-identify somebody else's disc.

One entry is now ground truth. The University disc was scanned on 2026-07-25 and its
fingerprint, label, identifying file and SafeDisc finding are recorded; its listing is
a regression fixture in `tests/fixtures/discs/`. The remaining six are one
`flashgames scan --learn` each. Two tests keep the flag honest: `verified` requires a
recorded fingerprint, and an unverified entry may not claim `drm.confirmed`.

---

## 0. Design principles

1. **The user never sees a terminal.** Every command the app runs is wrapped in a
   progress step with a plain-English label. An "Expert" toggle reveals the raw
   command and its output for people who want it.
2. **One authorisation prompt, not twenty.** All privileged work happens in a
   single batched helper invocation via polkit. The GUI itself **never** runs as
   root.
3. **Everything is resumable and idempotent.** Discs get deferred, laptops get
   closed, Wi-Fi drops. Re-running any step must be safe.
4. **Per-game isolation.** One Wine prefix per title. A broken prefix can be
   deleted and rebuilt without touching anything else.
5. **Data, not code.** Per-title quirks (Windows version, winetricks verbs, known
   DRM, patch links) live in a JSON database that ships with the app and can be
   updated independently. Never hardcode a game name in a `.py` file.
6. **Honest about failure.** If a disc's DRM cannot work under Wine, say so
   clearly and immediately rather than burning the user's afternoon.
7. **Light on the hardware.** The reference machine is a 2012 laptop. Budget:
   < 250 MB RSS idle, < 3 s cold start.

---

## 1. Technology choices

| Concern | Choice | Rationale |
|---|---|---|
| Language | **Python 3.12** | Ships with Ubuntu 24.04; fast to iterate; excellent subprocess/D-Bus story. |
| GUI | **GTK4 + libadwaita** via PyGObject | Native on Ubuntu 24.04 (GTK 4.14 / libadwaita 1.5 already present), low memory, correct look on GNOME, good a11y. |
| Async | `asyncio` + `Gio` main-loop integration | Long-running rips/installs must not block the UI. |
| State | **SQLite** (`sqlite3` stdlib) | Single-file library DB, transactional, no server. |
| PE parsing | **`pefile`** (pure Python, vendored) | DRM detection needs to read PE sections/imports of Windows `.exe`s. |
| Device events | **udisks2 over D-Bus** | Real-time disc-insert detection without polling or root. |
| Packaging | `.deb` (primary) + **AppImage** (USB) | `.deb` gets clean apt dependency resolution; AppImage is the portable USB artefact. |
| Tests | `pytest`, `pytest-asyncio`, `xvfb` in CI | Disc behaviour is faked with fixture trees — CI needs no optical drive. |

**Rejected:** Electron (RAM), Tauri (Rust toolchain complexity for contributors),
running the GUI as root (unacceptable), Flatpak as the primary channel (sandbox
friction with `/dev/sr0` and loop devices — offer it later as a secondary target
with explicit `--device=all`).

---

## 2. Repository layout

```
FlashGames/
├── README.md
├── LICENSE
├── pyproject.toml
├── Makefile                       # dev, build-deb, build-appimage, usb-kit
├── docs/
│   ├── IMPLEMENTATION_PLAN.md     # this file
│   ├── USER_GUIDE.md
│   └── TROUBLESHOOTING.md
├── src/flashgames/
│   ├── __init__.py
│   ├── cli.py                     # headless entry point: flashgames <cmd>
│   ├── app.py                     # GTK application entry point
│   ├── core/
│   │   ├── models.py              # dataclasses: SystemReport, DiscReport, Title…
│   │   ├── paths.py               # XDG path resolution
│   │   ├── db.py                  # SQLite schema + migrations
│   │   ├── log.py                 # structured logging + redaction
│   │   └── runner.py              # async subprocess wrapper w/ progress parsing
│   ├── probe/                     # FEATURE 1
│   │   ├── cpu.py  memory.py  gpu.py  os_info.py
│   │   ├── optical.py             # drive presence + read/write capabilities
│   │   ├── storage.py             # free space on install target
│   │   ├── software.py            # wine/winetricks/lutris/bottles/i386 detection
│   │   └── report.py              # aggregate + PASS/WARN/FAIL verdicts
│   ├── provision/                 # FEATURE 2a
│   │   ├── plan.py                # compute ordered step list from SystemReport
│   │   ├── steps/                 # one module per installable component
│   │   └── helper.py              # privileged side, invoked via pkexec
│   ├── disc/                      # FEATURE 2b
│   │   ├── mount.py               # udisks2 mount/unmount, loop-setup
│   │   ├── fingerprint.py         # stable disc identity
│   │   ├── scan.py                # filesystem walk + artefact collection
│   │   ├── drm/                   # one detector module per scheme
│   │   ├── pe.py                  # PE header/section/import inspection
│   │   └── verdict.py             # combine signals -> DiscReport
│   ├── prefix/                    # FEATURE 3a
│   │   ├── manager.py             # create/destroy/repair Wine prefixes
│   │   ├── winecfg.py             # set Windows version programmatically
│   │   ├── tricks.py              # winetricks verb execution
│   │   └── dosdevices.py          # map CD/ISO into the prefix as a CD-ROM
│   ├── library/                   # FEATURE 3b
│   │   ├── catalog.py             # games CRUD
│   │   ├── launcher.py            # generate launch scripts + .desktop entries
│   │   └── watcher.py             # udisks2 signal -> "disc inserted" events
│   ├── imaging/                   # FEATURE 4
│   │   ├── rip.py                 # ddrescue wrapper w/ progress
│   │   ├── burn.py                # xorriso/wodim/growisofs wrapper
│   │   └── isomount.py            # udisksctl loop-setup + mount
│   ├── titledb/
│   │   ├── loader.py              # load/merge/refresh titles.json
│   │   └── data/titles.json       # seed compatibility database
│   └── ui/
│       ├── window.py              # AdwApplicationWindow shell
│       ├── pages/                 # welcome, healthcheck, setup, discdoctor,
│       │                          # shelf, vault, settings
│       ├── widgets/               # GameTile, StepRow, VerdictBadge, ProgressCard
│       └── style.css
├── data/
│   ├── org.flashgames.App.desktop
│   ├── org.flashgames.helper.policy      # polkit action definitions
│   └── icons/
├── packaging/
│   ├── debian/
│   ├── appimage/
│   └── usb-kit/START-HERE.sh
├── tests/
│   ├── fixtures/discs/            # fake disc trees per DRM scheme
│   └── ...
└── .github/workflows/
    ├── ci.yml
    └── release.yml
```

### XDG runtime paths

```
~/.config/flashgames/config.toml            # user settings
~/.local/share/flashgames/library.db        # SQLite catalog
~/.local/share/flashgames/prefixes/<slug>/  # one Wine prefix per game
~/.local/share/flashgames/isos/             # ripped images
~/.local/share/flashgames/logs/             # rotating logs
~/.cache/flashgames/                        # downloaded patches, art, titledb
~/.local/share/applications/                # generated .desktop launchers
```

---

## 3. Feature 1 — Health Check (system probe)

Runs automatically on first launch and on demand. Must complete in **under 3
seconds** and require **no privileges**.

### 3.1 What to collect

| Item | Source | Notes |
|---|---|---|
| CPU model, cores, arch, flags | `lscpu -J`, `/proc/cpuinfo` | Need `x86_64`. Record `lm`, `sse2`. |
| RAM total/available | `/proc/meminfo` | `MemTotal`, `MemAvailable`. |
| GPU + driver | `lspci -nn` (class `03xx`), `glxinfo -B` | Capture GL renderer + GL version; Intel HD 4000 → GL 3.3. |
| Vulkan | `vulkaninfo --summary` | Optional; enables DXVK path. Absent is fine. |
| OS | `/etc/os-release`, `uname -r` | Warn if not Ubuntu 22.04/24.04 family. |
| Session type | `$XDG_SESSION_TYPE` | Wayland needs different fullscreen handling than X11. |
| i386 architecture | `dpkg --print-foreign-architectures` | Required for 32-bit games. |
| Optical drive | `lsblk -J -o NAME,TYPE,RM,RO,SIZE,MODEL,LABEL,MOUNTPOINT` filtered to `TYPE=rom`; `/dev/sr*` | |
| Drive capabilities | `/proc/sys/dev/cdrom/info` | Parse `Can write CD-R:`, `Can write DVD-R:`, `Can read DVD:` — gates the burner UI. |
| Free space | `shutil.disk_usage(install_root)` | |
| Existing tooling | `shutil.which()` for `wine`, `wine64`, `winetricks`, `lutris`, `bottles`, `ddrescue`, `xorriso`, `wodim`; plus `flatpak list --app --columns=application` | Detect *and reuse* what's already there. |
| Wine version | `wine --version` | Warn below current stable. |
| Network reachability | HEAD to `dl.winehq.org` | Determines whether offline USB cache is needed. |

### 3.2 Minimum / recommended requirements

```python
MINIMUM = Requirements(
    arch="x86_64", cpu_cores=2, ram_mb=3500, free_disk_gb=20,
    opengl_version=(2, 1), needs_optical=False,   # ISO-only mode is valid
)
RECOMMENDED = Requirements(
    arch="x86_64", cpu_cores=4, ram_mb=7500, free_disk_gb=60,
    opengl_version=(3, 3), needs_optical=True,
)
```

### 3.3 Output contract

Every check produces a `CheckResult`:

```python
@dataclass(frozen=True)
class CheckResult:
    key: str                # "ram", "optical_drive", ...
    label: str              # "Memory"
    status: Status          # PASS | WARN | FAIL | UNKNOWN
    detail: str             # "7.6 GB installed" — user-facing, no jargon
    raw: dict               # machine-readable, shown under Expert toggle
    remediation: str | None # "Free up 12 GB in your Home folder"
    blocks_install: bool
```

`SystemReport` aggregates these plus a `verdict` (`READY` / `READY_WITH_WARNINGS`
/ `BLOCKED`) and serialises to JSON for support-bundle export.

### 3.4 UI

A single scrollable page of `AdwActionRow`s with a green/amber/red badge each,
a headline verdict card at the top, and two buttons: **Fix it for me** (→ Feature
2) and **Copy report** (JSON to clipboard for troubleshooting).

### 3.5 CLI equivalent

`flashgames doctor [--json]` — same logic, no GTK import. Used by tests and by
support.

---

## 4. Feature 2 — One-Click Setup, then the Disc Doctor

Two distinct phases in one wizard flow.

### 4.1 Phase A — Provisioning (privileged)

**Architecture.** The GUI computes an ordered `ProvisionPlan` from the
`SystemReport`, then hands it to a helper executed **once** via
`pkexec /usr/libexec/flashgames-helper --plan <fd>`. The helper:

- validates the plan against a whitelist of allowed actions (never executes
  arbitrary strings from the GUI),
- streams newline-delimited JSON progress events back on stdout,
- is idempotent per step and records completion in `/var/lib/flashgames/state.json`.

Polkit action `org.flashgames.provision` with
`<allow_active>auth_admin_keep</allow_active>` so the whole run needs one prompt.

**Steps (each skipped if already satisfied):**

1. `dpkg --add-architecture i386`
2. Install WineHQ key → `/etc/apt/keyrings/winehq-archive.key`
3. Install deb822 source → `/etc/apt/sources.list.d/winehq-noble.sources`
   (derive the codename from `/etc/os-release`, do not hardcode `noble`)
4. `apt-get update`
5. `apt-get install -y --install-recommends winehq-stable`
   *Fallback:* if the WineHQ repo is unreachable, install distro `wine` +
   `wine32:i386` and record a WARN.
6. `apt-get install -y winetricks lutris`
7. `apt-get install -y gddrescue xorriso wodim cdrdao dvd+rw-tools udisks2 mesa-utils cabextract p7zip-full`
8. Add the user to `cdrom` group if not already a member (note: needs re-login;
   surface that clearly).
9. Post-install verification: re-run the relevant probes and confirm.

**Offline mode.** If a USB kit cache is present (`<usb>/packages/*.deb`), the
helper runs `apt-get install --no-download` against a local file repo built with
`dpkg-scanpackages`, skipping steps 2–4.

**Progress event schema** (helper → GUI, one JSON object per line):

```json
{"step":"install_wine","state":"running","pct":42,"message":"Unpacking wine-stable…"}
{"step":"install_wine","state":"done","pct":100,"duration_s":91.4}
{"step":"install_wine","state":"failed","error":"E: Unable to locate package","hint":"..."}
```

### 4.2 Phase B — The Disc Doctor

Launched immediately after provisioning succeeds. Presented as a friendly loop:
*"Pop in a disc and I'll take a look."* Each disc takes ~20–60 s.

**Skippable at any point** — a persistent **"I'll do this later"** button records
state and drops the user straight to the (empty) Game Shelf. Deferred discs are
resumable from Shelf → **Check another disc**.

#### Pipeline per disc

1. **Wait for media.** `library/watcher.py` already listens to udisks2; reuse it.
2. **Mount read-only.** Prefer the existing auto-mount at
   `/media/$USER/<LABEL>`; otherwise `udisksctl mount -b /dev/sr0` (no root
   needed — polkit allows it for the active session).
3. **Fingerprint** (`disc/fingerprint.py`). Do **not** hash 700 MB. Compute:
   - ISO9660 volume label, volume set ID, creation timestamp (from the PVD at
     sector 16, offset 0x08D–0x08F for label, 0x32D for creation date),
   - total sector count,
   - SHA-256 over a canonical, sorted listing of `relative/path|size` for every
     file on the disc.
   Combine into `fg1:<sha256-of-those-fields>`. Stable, fast, collision-safe
   enough to identify a title.
4. **Scan** (`disc/scan.py`). Walk the tree, collect: candidate executables,
   `autorun.inf` target, `setup.exe`/`install.exe`, file count, total size,
   presence of known DRM artefact filenames.
5. **PE inspection** (`disc/pe.py`) on the autorun target and top-3 largest
   `.exe`s: section names, imported DLLs, entry-point section, overlay size,
   whether the `.exe` is a small stub with a sibling `.icd`.
6. **DRM detection** (`disc/drm/*.py`). Each detector returns
   `(scheme, confidence 0.0–1.0, evidence: list[str])`.

   | Scheme | Primary signals |
   |---|---|
   | **SafeDisc** | `00000001.TMP`, `CLCD16.DLL`, `CLCD32.DLL`, `CLOKSPL.EXE`, `DPLAYERX.DLL`, `drvmgt.dll`, `secdrv.sys`; main EXE is a stub with matching `.icd`; the `BoG_ *90.0&!!` signature string in the stub. |
   | **SecuROM** | `CMS16.DLL`, `CMS_95.DLL`, `CMS_NT.DLL`, `SINTF16.DLL`, `SINTF32.DLL`, `SINTFNT.DLL`; PE sections `.cms_t` / `.cms_d` / `.securom`. |
   | **StarForce** | `protect.dll`, `prostart.exe`, `sfdrv01.sys`, `sfsync02.sys`, `protect.exe`. |
   | **LaserLock** | `LASERLOK/` directory, `NOMOUSE.SP`. |
   | **TAGES** | `Tages.dll`, `devil*.dll`, `Wave.aif` decoys. |
   | **CD-Cops** | `CDCOPS.DLL`, `.GZ_` / `.W_X` files. |
   | **SafeCast / Macrovision** | `IOSLINK.*`, Macrovision version strings. |
   | **Plain disc check** | `autorun.inf` + a volume-label comparison in the EXE strings, no protection driver present. |

7. **Physical-protection probe** (optional, `--deep`, ~2 min). Some schemes rely
   on deliberately unreadable "weak sectors". Read a sparse sample of raw sectors
   with `dd iflag=direct bs=2048 count=1 skip=N conv=noerror` across the disc; a
   cluster of unreadable sectors *outside* the file data region is strong
   evidence of physical protection — and a warning that ripping to ISO will not
   reproduce it.
8. **Title lookup** (`titledb/loader.py`). Match fingerprint → volume label →
   fuzzy name. Merge known-good settings.
9. **Verdict** (`disc/verdict.py`).

```python
class Playability(StrEnum):
    GREEN  = "should just work"
    AMBER  = "works with a fix we can guide you through"
    RED    = "blocked by copy protection"
    UNKNOWN = "not in our database — worth a try"
```

#### Verdict rules (encode these, keep them tunable in `data/rules.toml`)

- No protection artefacts + Wine ≥ stable → **GREEN**.
- SafeDisc/SecuROM detected **and** an official publisher patch exists in the
  title DB → **AMBER** with a "Get the official patch" action.
- SafeDisc/SecuROM detected, no known patch → **RED**, with an explanation:
  *"This disc uses SafeDisc copy protection, which needs a Windows driver
  Microsoft removed in 2015. Wine can't emulate it. Your options: check if the
  publisher released a patch, or run this title in a Windows XP virtual
  machine."*
- StarForce/TAGES (kernel-driver based) → **RED** with the same framing.
- Title in DB with `wine_verdict: platinum|gold` → **GREEN** regardless, and
  apply its recommended settings.

#### Remediation actions offered

- **Install runtimes** — run the title's `winetricks` verbs into its prefix.
- **Set Windows version** — apply the DB's recommended XP/Vista/7 value.
- **Download official patch** — only from URLs present in the signed title DB,
  each with a SHA-256 that is verified before use. Never from arbitrary input.
- **Open WineHQ AppDB / PCGamingWiki page** for the title.
- **Rip to ISO first** (Feature 4) — recommended for visibly scratched media.

### 4.3 Legal and ethical guardrails

This constrains what gets built, so it is a requirement, not a footnote:

- FlashGames **does not bundle, host, mirror, or auto-fetch** no-CD cracks,
  keygens, or DRM-circumvention binaries, and contains no code that defeats a
  protection scheme.
- It **does** identify protection schemes, explain them in plain language, and
  link to **official publisher patches** and community documentation.
- Ripping a disc you own to an ISO for personal backup is a normal feature and is
  supported; the app does not attempt to defeat protection while doing so, and it
  tells the user when the resulting ISO will not satisfy a protection check.
- The title database schema has a `patch_source` field constrained to
  `official | community_docs` — no third category.

---

## 5. Feature 3 — Game Shelf and per-game launchers

### 5.1 Wine prefix per game

`prefix/manager.py` creates `~/.local/share/flashgames/prefixes/<slug>/`:

```bash
WINEPREFIX=<path> WINEARCH=win32 wineboot --init      # win32 unless the title DB says win64
```

Default to `WINEARCH=win32` for XP/Vista-era titles — many 32-bit installers and
DRM stubs misbehave in a win64 prefix. `WINEARCH` is fixed at creation and cannot
be changed later; record it in the DB.

**Setting the Windows version without the GUI.** Do not shell out to `winecfg`.
Apply registry values directly:

```bash
WINEPREFIX=<p> wine reg add 'HKLM\Software\Microsoft\Windows NT\CurrentVersion' \
  /v CurrentVersion /t REG_SZ /d 5.1 /f          # XP=5.1, Vista=6.0, Win7=6.1
WINEPREFIX=<p> wine reg add 'HKLM\Software\Microsoft\Windows NT\CurrentVersion' \
  /v CurrentBuildNumber /t REG_SZ /d 2600 /f     # XP=2600, Vista=6002, Win7=7601
WINEPREFIX=<p> wine reg add 'HKLM\System\CurrentControlSet\Control\ProductOptions' \
  /v ProductType /t REG_SZ /d WinNT /f
```
Also set `CSDVersion` (`Service Pack 3` for XP). Keep the exact value table in
`prefix/winecfg.py` as a single dict — it is the canonical mapping.
`winetricks winxp|vista|win7` is an acceptable alternative implementation; if you
use it, still verify the registry afterwards.

**Mapping the disc into the prefix as a real CD-ROM** — this is the detail that
most guides get wrong and it matters for DRM-lite discs that check the volume
label:

```bash
cd "$WINEPREFIX/dosdevices"
ln -sfn /media/$USER/GAMEDISC  d:       # the mount point → drive letter
ln -sfn /dev/sr0               'd::'    # the *device node*, double colon
```
The `d::` symlink is what makes Wine report drive D: as `DRIVE_CDROM` and expose
the real volume label and serial. Without it, discs mounted at a path are seen as
a fixed disk and label checks fail. For ISOs, point `d::` at the loop device
returned by `udisksctl loop-setup`.

### 5.2 Install and launch

- Run the disc's installer inside the prefix; capture the install directory it
  chose by diffing `drive_c/` before/after, or by reading the game's uninstall
  registry key.
- Generate `~/.local/share/flashgames/prefixes/<slug>/launch.sh`:

```bash
#!/usr/bin/env bash
set -euo pipefail
export WINEPREFIX="…/prefixes/<slug>"
export WINEDLLOVERRIDES="…"     # from title DB
export WINEDEBUG=-all           # or fixme-all when Expert logging is on
exec wine "C:\\Program Files\\<Game>\\game.exe" "$@"
```

- Generate `~/.local/share/applications/flashgames-<slug>.desktop` so the game
  appears in the Ubuntu app grid and dash search. Include `StartupWMClass` where
  known so the taskbar icon matches.
- Optional per-title knobs from the DB: virtual desktop size (fixes many
  fullscreen-resolution crashes on Wayland), `dgVoodoo`/DXVK selection, CPU
  affinity pinning for games that break on multicore, `mwo=force` for
  mouse-capture issues.

### 5.3 The Shelf UI

- Responsive `GtkFlowBox` of `GameTile` widgets. Each tile: cover art, title,
  status badge, and a big **PLAY** button on hover/focus.
- Badges: ✅ Ready · ⚠️ Needs a fix · 💿 Insert disc · 📀 ISO available · ⏳ Not
  checked yet.
- Cover art: user can drop an image on the tile; otherwise use the extracted
  icon from the game EXE (`pefile` resource extraction) — no automatic scraping
  of third-party art.
- Sort/filter: recently played, alphabetical, "needs attention".
- Empty state is a friendly call to action, not a blank grid.

### 5.4 Disc-insert highlighting (the fun bit)

`library/watcher.py` subscribes on the **system bus** to
`org.freedesktop.DBus.ObjectManager.InterfacesAdded` and
`PropertiesChanged` for `org.freedesktop.UDisks2.Block` /
`…UDisks2.Drive`. On a drive whose `MediaAvailable` flips to `true`:

1. Debounce 1.5 s (drives spin up and report twice).
2. Mount read-only, fingerprint (fast path: volume label + size only).
3. Look up in the catalog.
4. **Match:** scroll the tile into view, pulse a highlight animation, raise a
   toast — *"Rollercoaster Tycoon is in the drive. Ready to play?"* — with a
   **Play now** action.
5. **No match:** toast — *"New disc detected. Check it out?"* → Disc Doctor.

Fallback for systems without udisks2 events: poll `lsblk` every 2 s while the
window is focused. Never poll while unfocused (battery).

### 5.5 Data model (SQLite)

```sql
CREATE TABLE games (
  id INTEGER PRIMARY KEY,
  slug TEXT UNIQUE NOT NULL,
  title TEXT NOT NULL,
  fingerprint TEXT,                    -- fg1:…
  volume_label TEXT,
  prefix_path TEXT,
  wine_arch TEXT,                      -- win32 | win64
  windows_version TEXT,                -- xp | vista | win7
  install_dir_win TEXT,                -- C:\Program Files\…
  exe_path_win TEXT,
  playability TEXT,                    -- green|amber|red|unknown
  drm_scheme TEXT,
  cover_path TEXT,
  created_at TEXT, last_played_at TEXT, play_count INTEGER DEFAULT 0
);
CREATE TABLE discs (
  id INTEGER PRIMARY KEY, game_id INTEGER REFERENCES games(id),
  disc_number INTEGER, fingerprint TEXT, volume_label TEXT,
  scanned_at TEXT, scan_json TEXT      -- full DiscReport
);
CREATE TABLE images (                  -- ISOs
  id INTEGER PRIMARY KEY, game_id INTEGER REFERENCES games(id),
  path TEXT, sha256 TEXT, size_bytes INTEGER,
  rip_errors INTEGER, ddrescue_map_path TEXT, created_at TEXT
);
CREATE TABLE findings (
  id INTEGER PRIMARY KEY, disc_id INTEGER REFERENCES discs(id),
  scheme TEXT, confidence REAL, evidence_json TEXT
);
CREATE TABLE events (                  -- launch history, errors
  id INTEGER PRIMARY KEY, game_id INTEGER, kind TEXT, at TEXT, detail_json TEXT
);
CREATE TABLE schema_version (version INTEGER NOT NULL);
```

### 5.6 Title database schema (`titledb/data/titles.json`)

```json
{
  "schema": 1,
  "updated": "2026-07-25",
  "titles": [
    {
      "id": "example-game-2003",
      "name": "Example Game",
      "year": 2003,
      "match": {
        "fingerprints": ["fg1:…"],
        "volume_labels": ["EXAMPLE_GAME"],
        "files": ["EXAMPLE/GAME.EXE"]
      },
      "drm": { "scheme": "safedisc", "version": "2.51" },
      "wine": {
        "windows_version": "xp",
        "arch": "win32",
        "winetricks": ["d3dx9", "vcrun2005", "corefonts"],
        "dll_overrides": {},
        "virtual_desktop": "1024x768",
        "appdb_url": "https://appdb.winehq.org/objectManager.php?sClass=application&iId=0000",
        "verdict": "gold"
      },
      "patches": [
        {
          "kind": "official",
          "label": "Publisher 1.2 patch (removes disc check)",
          "url": "https://…",
          "sha256": "…",
          "patch_source": "official"
        }
      ],
      "notes": "Needs the CD in the drive on first run only."
    }
  ]
}
```

Ship a small seed set. Refresh from
`https://raw.githubusercontent.com/mgb00001/FlashGames/main/src/flashgames/titledb/data/titles.json`
on a manual **Check for updates** action — merge by `id`, never auto-execute
anything from it, and validate against a JSON Schema before merging.

---

## 6. Feature 4 — Disc Vault (ISO rip, mount, burn)

### 6.1 Rip

```bash
ddrescue -b 2048 -n -v /dev/sr0 <out>.iso <out>.map     # pass 1: fast, no scraping
ddrescue -b 2048 -d -r3 -v /dev/sr0 <out>.iso <out>.map # pass 2: direct, retry bad areas
```

- Two-pass is deliberate: pass 1 grabs everything readable quickly; pass 2 grinds
  only on the damaged regions. The `.map` file makes the whole thing resumable
  after a cancel or a crash — keep it alongside the ISO permanently.
- Parse ddrescue's stderr for `rescued:`, `pct rescued:`, `bad areas:` to drive a
  progress bar and a final quality report.
- Show a clear result: *"Recovered 100% — perfect copy"* vs. *"Recovered 99.7% —
  12 unreadable sectors. The game may still work; try it."*
- Record `sha256` and error count in `images`.
- **Expectation-setting, shown before the rip starts on any disc the Disc Doctor
  flagged as physically protected:** *"This disc uses copy protection that lives
  in deliberately damaged sectors. A backup copy won't include them, so the game
  may still ask for the original disc."*

Unmount the disc before ripping (`udisksctl unmount -b /dev/sr0`) — reading the
raw device while mounted gives inconsistent results.

### 6.2 Mount and play from ISO

No root required:

```bash
udisksctl loop-setup -r -f /path/game.iso      # → /dev/loop7
udisksctl mount -b /dev/loop7                  # → /media/$USER/GAMEDISC
```
Then symlink into the prefix as in §5.1, using the loop device for the `d::`
entry. On game exit: `udisksctl unmount -b /dev/loopN && udisksctl loop-delete -b /dev/loopN`.

Track loop devices in the app so a crash doesn't leak them; clean up orphans at
startup.

### 6.3 Burn

Gate the entire burner UI on `/proc/sys/dev/cdrom/info` reporting write
capability — many E6430 units shipped read-only drives.

```bash
# Blank a rewritable disc
wodim -v dev=/dev/sr0 blank=fast
# Burn a CD image
xorriso -as cdrecord -v dev=/dev/sr0 -eject -sao <image>.iso
# Burn a DVD image
growisofs -dvd-compat -Z /dev/sr0=<image>.iso
```

Verify after burn by reading the written disc back and comparing SHA-256 against
the source image (offer it; it doubles the time).

Also support **creating** an ISO from a folder (`xorriso -as mkisofs -J -R -V
LABEL -o out.iso srcdir/`) for people who already have game folders on disk.

---

## 7. Feature 5 — Installation image and USB deployment

### 7.1 Artefacts published per GitHub Release

| Artefact | Purpose |
|---|---|
| `flashgames_<ver>_amd64.deb` | Primary Ubuntu install; apt resolves GTK/PyGObject deps. |
| `FlashGames-<ver>-x86_64.AppImage` | Portable single file — the USB payload. |
| `flashgames-usb-kit-<ver>.tar.gz` | Full kit: AppImage + offline `.deb` cache + titles DB + `START-HERE.sh`. |
| `SHA256SUMS` | Checksums for all of the above. |

### 7.2 USB kit layout

```
FLASHGAMES/                      (copy this whole folder to the USB stick)
├── START-HERE.sh                # the only thing a user runs
├── START-HERE.desktop           # double-clickable alternative for GNOME Files
├── FlashGames-<ver>.AppImage
├── packages/                    # offline apt cache (see below)
│   ├── *.deb
│   └── Packages.gz
├── titles.json
├── README.txt                   # 10 lines, big text, no jargon
└── SHA256SUMS
```

`START-HERE.sh` must: verify checksums → check it's Ubuntu/Debian on x86_64 →
`chmod +x` the AppImage → launch it, passing `--usb-kit "$(dirname "$0")"` so the
app knows where the offline cache is.

**Filesystem gotcha to handle explicitly:** FAT32/exFAT do not preserve the
executable bit, so a double-clicked `START-HERE.sh` from a FAT32 stick will fail.
Mitigations, in order: (a) format the kit's stick as **exFAT** and document
right-click → *Run as a Program*; (b) ship `START-HERE.desktop` which GNOME can
launch after the user marks it trusted; (c) print the one-line fallback
(`bash /path/to/START-HERE.sh`) prominently in `README.txt`. Document all three —
this is the single most likely place a non-technical user gets stuck.

**Building the offline cache** (in CI, on an `ubuntu-24.04` runner):

```bash
apt-get install --print-uris -y winehq-stable winetricks lutris gddrescue \
    xorriso wodim cdrdao dvd+rw-tools mesa-utils cabextract p7zip-full \
  | grep -oP "(?<=')http[^']+" | xargs -n1 -P4 wget -q -P packages/
dpkg-scanpackages packages /dev/null | gzip -9c > packages/Packages.gz
```
Expect ~1.5–2.5 GB with i386 multiarch pulled in; note that in the release notes
and require a ≥ 8 GB stick. Offer a `--slim` kit (AppImage only, requires
internet) for people who have connectivity.

### 7.3 Build tooling

- **`.deb`**: `debian/` dir + `dpkg-buildpackage`, or `fpm`. Depends:
  `python3 (>= 3.12), python3-gi, gir1.2-gtk-4.0, gir1.2-adw-1, udisks2,
  policykit-1`. Recommends: `wine, winetricks, lutris, gddrescue, xorriso`.
  Ship the polkit policy to `/usr/share/polkit-1/actions/` and the helper to
  `/usr/libexec/flashgames-helper` (root:root 0755).
- **AppImage**: build on the oldest supported base (Ubuntu 22.04) for glibc
  compatibility. GTK4 + libadwaita inside an AppImage needs care — bundle
  `GSettings` schemas, GDK-Pixbuf loaders (`GDK_PIXBUF_MODULE_FILE`), GI
  typelibs, and set `GSETTINGS_SCHEMA_DIR`. Use `linuxdeploy` with the
  `gtk` plugin plus `python-appimage` for the interpreter. **Budget real time
  for this step — it is the highest-risk item in the plan.** If it proves
  intractable, fall back to shipping the `.deb` on the USB stick plus a
  `START-HERE.sh` that runs `apt install ./flashgames.deb`; the user experience
  is nearly identical and the risk drops to zero.
  Note the AppImage cannot install system packages by itself — it still invokes
  the polkit helper, which it extracts to a temp dir and runs via `pkexec`
  (accept the "unknown application" prompt wording, or require the `.deb` for
  provisioning and let the AppImage be run-only).
- **`.github/workflows/release.yml`**: on tag `v*` → build both, generate
  `SHA256SUMS`, assemble the USB kit, create the GitHub Release, upload assets.
- **`.github/workflows/ci.yml`**: on push/PR → ruff, mypy, pytest with xvfb,
  build the `.deb` as a smoke test.

---

## 8. UX flow (the "super fun and easy" requirement)

```
Welcome  →  Health Check  →  [Fix it for me]  →  Setup (progress)  →
Disc Doctor loop  →  Game Shelf
             ↑                                        │
             └──────────── "Check another disc" ──────┘
```

- **Welcome:** one sentence, one big button. A short animated illustration of a
  disc going into a drive.
- **Health Check:** traffic lights, no numbers unless Expert is on.
- **Setup:** a single progress card with a friendly running commentary
  ("Teaching Linux to speak Windows…"), an indeterminate-to-determinate bar, and
  a collapsed log.
- **Disc Doctor:** card per disc with a big verdict badge, the game's name if
  recognised, and at most three suggested actions. Always a visible **"I'll do
  this later"**.
- **Shelf:** the payoff screen. Tiles, cover art, play counts, disc-insert
  animation.
- **Tone:** warm and concrete. Never show a stack trace; show *"Something went
  wrong installing Wine. Here's what to try…"* with a **Copy details for support**
  button.
- **Accessibility:** full keyboard navigation, screen-reader labels on every
  actionable widget, respect `prefers-reduced-motion` (disable the pulse
  animation), minimum 4.5:1 contrast.
- **Optional flourish:** a retro CRT-scanline theme and a jewel-case-style tile
  design, toggleable in Settings. Fun should be opt-out-able, never in the way.

---

## 9. Error handling, logging, telemetry

- Structured logging to `~/.local/share/flashgames/logs/flashgames.log`
  (`RotatingFileHandler`, 5 × 2 MB). Every subprocess invocation logs argv, exit
  code, and truncated output.
- **Support bundle:** Settings → *Export diagnostics* → a zip containing the
  `SystemReport` JSON, the last log, the library DB schema dump (no file paths
  from `$HOME` beyond the app's own), and the last three `DiscReport`s. Redact
  the username from paths.
- **No telemetry, no network calls at startup.** The only outbound requests are:
  title-DB refresh (user-initiated), patch downloads (user-initiated), and the
  connectivity check during Health Check (HEAD, no payload).
- Crash handler: catch unhandled exceptions, show a dialog with the support-bundle
  button rather than dying silently.

---

## 10. Testing strategy

| Layer | Approach |
|---|---|
| Probe | Feed recorded fixture outputs (`lscpu -J`, `/proc/cpuinfo`, `/proc/sys/dev/cdrom/info`) — assert `CheckResult` verdicts. |
| DRM detection | `tests/fixtures/discs/<scheme>/` — fake directory trees plus small synthetic PE files with the right section names. Assert scheme + confidence. **No real discs in CI.** |
| Fingerprint | Golden test: a fixture tree must produce a byte-stable `fg1:` value across runs and platforms. |
| Provision | Run the helper against a `--dry-run` flag that logs instead of executing; assert the exact command sequence. Test plan computation from synthetic `SystemReport`s. |
| Prefix | Integration test gated on Wine being present (`@pytest.mark.wine`); create a throwaway prefix in `tmp_path`, set Win7, read the registry back. |
| Imaging | Generate a small ISO with `xorriso`, loop-mount it, rip it back, compare hashes. Burning is **manual QA only**. |
| Watcher | Mock the D-Bus signal; assert the highlight event fires once after debounce. |
| UI | Smoke tests under `xvfb-run`: app launches, each page constructs, no GTK criticals. |
| Manual QA matrix | Fresh Ubuntu 24.04 VM (no Wine) · E6430 with real discs · read-only optical drive · no optical drive at all · offline/USB-kit install · Wayland and X11. |

---

## 11. Milestones

| M | Deliverable | Definition of done |
|---|---|---|
| **M0** | Skeleton | Repo, `pyproject.toml`, CI green, `flashgames --version` runs, empty GTK window. |
| **M1** | Feature 1 | `flashgames doctor --json` and the Health Check page produce a correct report on the E6430. |
| **M2** | Feature 2a | Polkit helper provisions a clean 24.04 VM end-to-end, idempotently, with live progress. |
| **M3** | Feature 2b | Disc Doctor identifies all seed-DB titles and correctly flags SafeDisc/SecuROM on real discs. |
| **M4** | Feature 3 | One real game installs from disc into its own prefix, launches from the Shelf, and the tile highlights on insert. |
| **M5** | Feature 4 | Rip → mount → play from ISO works; burn verified on writable hardware. |
| **M6** | Feature 5 | Tagged release publishes `.deb` + AppImage + USB kit; a fresh machine goes from USB to playing with no terminal. |
| **M7** | Polish | Accessibility pass, USER_GUIDE.md, TROUBLESHOOTING.md, expanded titles DB. |

Suggested sequencing note: build the **CLI path first** for every feature, then
wrap it in GTK. It makes M1–M5 testable without a display and keeps the UI layer
thin.

---

## 12. Known risks

| Risk | Impact | Mitigation |
|---|---|---|
| GTK4/libadwaita AppImage packaging is fiddly | Blocks M6 | Fall back to `.deb`-on-USB (§7.3). Decide early, timebox to 2 days. |
| SafeDisc/SecuROM titles simply cannot run under Wine | User disappointment | Detect early, say so plainly in the Disc Doctor, point to the XP-VM route. Never promise what Wine can't do. |
| WineHQ repo layout / codename changes | Provisioning breaks | Derive codename from `/etc/os-release`; fall back to distro `wine` and WARN. |
| Aging pre-owned media is unreadable | Rip and install failures | `ddrescue` two-pass with resumable `.map`; report partial recovery honestly. |
| E6430 optical drive is read-only or absent | Burner/rip unavailable | Probe capabilities and hide the UI; ISO-only mode is a first-class path. |
| Wayland fullscreen/resolution issues with old games | Games launch to a black screen | Default to a virtual desktop for pre-2006 titles; make it a per-game toggle. |
| Title DB grows stale | Wrong recommendations | Manual refresh from GitHub raw, JSON-Schema validated, merged by `id`. |
| `pkexec` from an AppImage looks untrustworthy | User abandons setup | Prefer the `.deb` for provisioning; explain the prompt on screen before it appears. |

---

## 13. Remaining work

Every layer specified in this document is now written and tested. **Nothing on this
list is blocked on code that does not exist** — it is all validation that needs
physical media, a second machine, or a person watching a Windows installer.

Steps 1–3 and 5–6 of the original list are done. What follows replaces them.

### 13.1 Remaining tasks, in priority order

| # | Task | Blocked on | Effort |
|---|---|---|---|
| **1** | Capture the six remaining discs | The discs, one at a time | ~5 min each |
| **2** | Get one game actually launching | A non-SafeDisc disc | Half a day |
| **3** | Exercise rip → mount → play from ISO | A disc worth copying | ~1 hour |
| **4** | Build the `.deb` locally and test the USB kit | `debhelper`, a spare stick | ~1 hour |
| **5** | Provision a clean Ubuntu 24.04 VM | A VM | ~1 hour |
| **6** | Burn verification | A blank disc | ~30 min |
| **7** | Expand the title database beyond the shelf | Nothing; ongoing | ongoing |

**1. Capture the six remaining discs.** One command each, with the disc mounted:

```bash
flashgames scan /media/$USER/<LABEL> --device /dev/sr0 --learn \
  --into src/flashgames/titledb/data/titles.json
```

Add `--title-id <id>` when the disc is not recognised yet (`flashgames titles` lists
the ids). Then add the disc as a case in `tests/test_real_discs.py`, the way
`sims2-university-disc1.listing` is, so its fingerprint and detection are pinned.

Note that *The Sims 2: University* is a two-disc set and only disc 1 is captured; the
same is likely true of others. Each disc gets its own fingerprint under the same
title.

**2. Get one game actually launching.** *Jazz Jackrabbit 2* is the spike: 1998, no
protection product, 640×480, no 3D. `flashgames install` builds the prefix, maps the
disc as a real CD-ROM and runs the installer; `flashgames play <slug>` starts it.
This is the only part of M4 that no test can stand in for, and it is the first
genuinely motivating milestone.

Expect to iterate on `library/installer.py`'s install-location detection. It tries
the uninstall registry key first and falls back to diffing `drive_c`; both are
reasonable and neither has met a real 1998 installer.

**3. Exercise the Disc Vault.** `flashgames rip`, then loop-mount the result and play
from it. The two-pass ddrescue logic and its progress parsing are tested against
recorded output but have never driven the real tool.

**4. Build the `.deb` and test the USB kit.** `make build-deb` once `debhelper` and
`dh-python` are installed, then `make usb-kit` (add `OFFLINE=1` for the ~2 GB apt
cache). Copy the resulting `FLASHGAMES` folder to an **exFAT** stick and try the
double-click path on a machine that has never seen FlashGames. §7.2's FAT32
executable-bit problem is the single most likely place a non-technical user gets
stuck, and it can only be confirmed by doing it.

**5. Provision a clean VM.** M2 has only run against a machine that already had Wine
and the WineHQ repository configured, so the interesting half of the plan — adding
the key, writing the sources file, installing Wine from scratch — is still untested
against a real apt. This is the last gap in M2's definition of done.

**6. Burn verification.** Manual QA by design (§10). The reference drive *can* write,
which the risk table in §12 assumed it might not.

### 13.2 Outstanding problems

Ordered by how likely they are to bite.

| Problem | Impact | Where |
|---|---|---|
| **Install-location detection has never met a real installer** | `flashgames install` may finish without knowing where the game went | `library/installer.py` |
| **DRM confidence weights are tuned against one real disc** | A clean disc could trip a detector, or a protected one score low | `disc/drm/base.py` |
| **Offline USB-kit mode is entirely untested** | The kit's whole reason for existing | `provision/steps/apt.py` |
| **Wayland fullscreen behaviour unknown** | Old games may launch to a black screen | per-title `virtual_desktop` |
| **`_device_for_drive` guesses on multi-drive machines** | A redundant scan; harmless but sloppy | `library/watcher.py` |
| **The polkit prompt wording has never been seen** | It is the one moment a user decides to trust the app | `data/org.flashgames.helper.policy` |
| **No cover art pipeline** | Tiles show a placeholder | `ui/widgets.py`, §5.3 |
| **Title-DB refresh is written but never exercised** | Merge-by-id and schema rejection are tested; the download is not | `titledb/loader.py`, §5.6 |

Two smaller ones worth writing down:

- **`jsonschema` on this machine is 4.10.3, below the 4.18 floor** in `pyproject.toml`.
  It works, but the pinned floor is not what is actually being tested against locally.
  CI installs a current version.
- **The reference machine could not create a venv** (`python3.12-venv` absent), so
  local development used `pip install --target .devtools`. `make dev` is still the
  supported path; the directory is gitignored.

### 13.3 Requirements to finish

**Hardware and media**

- The six uncaptured discs, plus disc 2 of the Sims 2: University set
- At least one blank CD-R or DVD-R for burn verification
- A USB stick of ≥ 8 GB, formatted **exFAT** (FAT32 loses the executable bit)
- A clean Ubuntu 24.04 VM with no Wine installed

**Software on the build machine**

```bash
sudo apt install python3.12-venv          # so `make dev` works
sudo apt install debhelper dh-python devscripts lintian   # so `make build-deb` works
```

**Human judgement**

- Someone to click through a Windows installer once per game. This is not
  automatable and should not be: these are consumer installers with EULA screens and
  directory pickers, and pretending otherwise produces a hang rather than an install.
- A decision on whether the six remaining discs go into the *shipped* database
  (`--into src/…/titles.json`) or only a personal overlay. Shipping them helps
  everyone with the same discs; it also means the project asserts facts about discs
  it cannot re-verify.

### 13.4 A standing caution

The DRM detectors have now seen exactly one real disc. That disc scored 99% and was
correct, which is encouraging and is not the same as being calibrated. If a real
SafeDisc disc scores lower than expected, or a clean disc trips a detector, retune
the weights in `disc/drm/base.py` and add that disc as a regression fixture — the
fixture matters more than the retune, because it is what stops the next adjustment
undoing this one.
