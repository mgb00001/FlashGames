# Decisions and departures from the plan

`IMPLEMENTATION_PLAN.md` is the brief. Where the build differs from it, the reason
is recorded here rather than buried in a commit message. Everything not listed here
follows the plan as written.

## 1. The PE reader is self-contained instead of vendoring `pefile`

**Plan:** section 1 chooses `pefile` (pure Python, vendored) for PE parsing.

**Built:** `flashgames/disc/pe.py`, about 200 lines, reads the DOS header, COFF and
optional headers, the section table and the import directory directly.

**Why:** DRM detection needs exactly four facts from an executable — section names,
imported DLLs, the entry-point section, and the overlay size. That is a small,
well-specified slice of the format. Reading it directly removes a vendored
dependency from the `.deb`, and it means the detector tests build synthetic PE files
and parse them for real on any platform, with nothing to vendor and no binary blobs
in the repo.

`pefile` remains an optional extra (`pip install flashgames[art]`) for icon and
resource extraction in plan section 5.3, where the resource tree genuinely warrants a
library.

## 2. `fg1:` covers the file listing only

**Plan:** section 4.2 step 3 folds the ISO9660 volume label, volume set ID, creation
timestamp and sector count into the `fg1:` hash alongside the listing digest.

**Built:** `fg1:` is a SHA-256 over the sorted, lowercased `path|size` listing. The
four volume-descriptor fields are parsed by `read_pvd()` and carried alongside the
fingerprint in `DiscScan`, where the title matcher and the UI use them.

**Why:** those four fields are only readable from a raw device or an ISO. When a disc
has already been auto-mounted and all we have is a directory, they are absent — so
including them would make the same disc hash differently depending on how it was
accessed. Plan section 10 requires `fg1:` to be byte-stable across runs and
platforms, and those two requirements cannot both hold. Stability wins, because
stored fingerprints in the title database depend on it. Paths are lowercased for the
same reason: the same disc mounted with Joliet, Rock Ridge or bare ISO9660 name
mangling must produce one value.

A golden test in `tests/test_fingerprint.py` pins the digest.

## 3. `Playability` values are machine tokens, with the prose as a property

**Plan:** section 4.2 defines `Playability` as a `StrEnum` whose *values* are the
plain-English phrases (`GREEN = "should just work"`), while section 5.5 defines the
`games.playability` column as `green|amber|red|unknown`.

**Built:** the enum values are the tokens; `Playability.GREEN.summary` returns
"should just work".

**Why:** the two sections of the plan disagreed, and the database column has to win —
it is what gets stored, indexed and matched. Nothing is lost: the prose is still
defined in one place and is what the verdict badge shows.

## 4. Add-ons share the base game's Wine prefix

**Plan:** design principle 4 is one Wine prefix per title, and the title database
schema has no notion of one title depending on another.

**Built:** two optional fields on a title, `requires_base` and `prefix_group`, plus
`TitleDatabase.prefix_group_for()` which resolves an add-on to its base game's
prefix.

**Why:** five of the seven discs on the test shelf are Sims expansion or stuff packs.
An expansion pack installed into its own empty prefix has nothing to extend and its
installer will fail. Per-game isolation still holds at the level that matters — a
broken Sims 2 prefix can be deleted and rebuilt without touching Jazz Jackrabbit —
but the unit of isolation is the *game family*, not the disc. The Disc Doctor says so
in plain English when it recognises an add-on.

## 5. Every probe goes through a `Host` seam

**Plan:** section 3 lists the commands and files each check reads; section 10 says to
feed recorded fixture outputs to the probes.

**Built:** `flashgames/probe/host.py` defines a `Host` protocol (`read_text`, `run`,
`which`, `disk_usage`, `glob`, `env`, `http_head`). `RealHost` talks to the machine;
the test suite passes a fixture-backed host.

**Why:** it is what makes section 10's fixture strategy actually possible, and it
means the whole probe layer — including the `/proc/sys/dev/cdrom/info` column parsing
and the lsblk walk — is tested on a machine that has neither Linux nor an optical
drive. No behaviour changes; it is purely where the I/O boundary sits.

## 6. Seed database entries are marked unverified, and no patch URLs are invented

**Plan:** section 5.6 ships "a small seed set", with `patches[]` entries carrying a
URL and a SHA-256.

**Built:** all nine seed entries (the seven test discs plus the two Sims base games
they depend on) carry `"verified": false`, `drm.confirmed: false`, and an empty
`patches` array. `match` is empty where the volume label and fingerprint are not yet
known. Where a scheme is listed it reflects what the publisher and era imply, and the
Disc Doctor's own finding always overrides it.

**Why:** a patch entry requires a SHA-256 that is verified before the download runs,
and a checksum cannot be guessed. A wrong volume label would mis-identify somebody
else's disc. `verified: false` is the honest state until a real disc has been
scanned, and the schema now carries that flag so the UI can say so.

The related choice: `search_urls()` builds *search* links for WineHQ AppDB,
PCGamingWiki and ProtonDB from the title name rather than storing AppDB object ids. A
wrong id sends the user confidently to the wrong game; a search always lands
somewhere useful.

## 7. Two robustness fixes found while building

Neither changes the design, but both are behaviours the plan asks for that needed
explicit code:

* **Migrations are atomic.** `sqlite3.executescript` issues an implicit `COMMIT`
  before it runs, which silently discarded the `BEGIN` wrapping each migration.
  `db.statements()` splits a migration script with `sqlite3.complete_statement` so
  each one applies inside a single transaction.
* **Tracebacks never reach the terminal.** `log.exception` was writing full
  tracebacks to stderr through the console handler. `ConsoleFormatter` strips
  exception text from console records only; the log file keeps the whole thing, and
  `--verbose` puts it back on screen. Plan section 8: "Never show a stack trace."

## 8. `ui/widgets.py` is one module, not a `widgets/` directory

**Plan:** section 2's layout lists `ui/widgets/` alongside `ui/pages/`.

**Built:** `ui/pages/` is a package with one module per screen, as specified.
`ui/widgets.py` is a single module holding `VerdictCard`, `StepRow`, `ProgressCard`
and `GameTile`.

**Why:** four widgets, about 250 lines, always imported together. Splitting them
across four files of sixty lines each would add navigation cost and no separation.
`pages/` genuinely benefits from being a package — the screens are independent and
each is substantial — so the asymmetry is deliberate rather than laziness.

## 9. `mypy --strict` is relaxed for the two modules that touch GTK

**Plan:** section 10 and the existing `pyproject.toml` run `mypy --strict` over all
of `src` and `tests`.

**Built:** an override sets `disallow_subclassing_any = false` and
`warn_return_any = false` for `flashgames.ui.*` and `flashgames.app`. Everything
else remains fully strict, and both modules keep their annotations.

**Why:** `gi` is a distro-provided C extension whose typelibs mypy cannot follow, so
`pyproject.toml` already resolves it with `follow_imports = "skip"`. That makes every
GTK class `Any`, and strict mode's `disallow_subclassing_any` then rejects
`class MainWindow(Adw.ApplicationWindow)` — which is the only way to write a GTK
application. The alternative was `# type: ignore` on every class statement and every
callback, which suppresses more real errors than the scoped override does. The
concession is bounded to the layer that cannot avoid it.

## 10. No AppImage: the USB kit carries the `.deb`

**Plan:** section 7.1 lists an AppImage as a release artefact and the USB payload.
Section 12 calls GTK4/libadwaita AppImage packaging the highest-risk item in the
build, says to decide early, and timeboxes it to two days. Section 7.3 documents the
fallback.

**Built:** the fallback. `packaging/usb-kit/build.sh` assembles a kit containing the
`.deb`, and `START-HERE.sh` installs it with `apt install ./flashgames.deb`. No
AppImage is produced. `packaging/appimage/README.md` records what building one would
involve so the decision can be revisited cheaply.

**Why:** beyond the bundling risk the plan already describes, there is an argument
that settles it. The AppImage's advantage is not needing an install step — but
FlashGames has to install system packages during provisioning regardless, so the
portable build removes no install step at all. Worse, it makes the one prompt that
matters *less* trustworthy: an AppImage must extract the helper to a temporary
directory and invoke it through `pkexec`, producing the "unknown application is
asking for permission" wording that section 12 itself flags as a reason users
abandon setup. The `.deb` route ships the helper at the exact path the polkit action
authorises, so the prompt names FlashGames properly.

## 11. `scan --learn` writes match keys, and `verified` gained a test-enforced meaning

**Plan:** section 13 step 2 describes capturing each disc by hand and suggests a
`--learn` flag "worth building as you go".

**Built:** `flashgames scan --learn [--title-id ID] [--into FILE]`, backed by
`titledb/learn.py`. It writes the fingerprint, volume label and one identifying file
into the user overlay, or into the bundled database with `--into`. It validates
against the JSON Schema before replacing anything and writes atomically.

The identifying file is chosen as the largest real executable rather than the first
candidate: on the first real disc that rule was the difference between recording
`TSBin/Sims2EP1.exe` (the game, stable across pressings) and `TSBin/TS2UPD.exe` (an
updater, which is not).

`--learn` deliberately never sets `verified` or invents a patch entry. It records
facts about the disc; judgement about whether the Wine settings are right stays with
a person. Two tests now enforce what the flag means: a `verified` title must carry a
fingerprint, and an unverified one may not claim `drm.confirmed`.

## 12. Dry-run treats the filesystem as empty

**Plan:** section 10 asks that the helper's `--dry-run` log its command sequence so a
test can assert it.

**Built:** in dry-run, `Context.exists()` returns False and `Context.read_file()`
returns None for every path, so a dry run always reports the full sequence of work as
if on a clean machine.

**Why:** the steps are idempotent, which means they inspect the machine and skip what
is already done. That is right in a real run and wrong in a dry run: the command
sequence a test asserts would otherwise depend on whatever apt sources the developer
happened to have configured. This was not theoretical — the reference machine already
had the WineHQ key installed, and the first version of these tests passed or failed
depending on it. Making dry-run deterministic also makes `--dry-run` answer the
question a user actually has, which is "what would this do", not "what would this do
given everything already on my machine".

The same work found a real bug worth recording: `read_file()` decoded as UTF-8, and
`/etc/apt/keyrings/winehq-archive.key` is binary, so merely *checking* whether the
key was installed crashed the helper on any machine that already had it. Presence is
now judged by size.
