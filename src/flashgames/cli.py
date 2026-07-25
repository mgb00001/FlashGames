"""Headless entry point.

The plan's sequencing note: build the CLI path first for every feature, then wrap
it in GTK. Everything here works over SSH with no display, which is also how the
tests drive it.
"""

from __future__ import annotations

import argparse
import contextlib
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from flashgames import __version__
from flashgames.core.log import get_logger, setup_logging
from flashgames.core.models import (
    DiscReport,
    Playability,
    Status,
    SystemReport,
    Verdict,
)

if TYPE_CHECKING:  # imported lazily at runtime to keep `--version` fast
    from flashgames.library.catalog import Catalog
    from flashgames.library.installer import InstallOutcome

__all__ = ["main"]

_STATUS_MARK = {
    Status.PASS: "OK  ",
    Status.WARN: "WARN",
    Status.FAIL: "FAIL",
    Status.UNKNOWN: "??  ",
}

_PLAYABILITY_MARK = {
    Playability.GREEN: "GREEN",
    Playability.AMBER: "AMBER",
    Playability.RED: "RED",
    Playability.UNKNOWN: "?",
}

_EXIT_OK = 0
_EXIT_WARNINGS = 0  # warnings are not a failure
_EXIT_BLOCKED = 2
_EXIT_USAGE = 64


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="flashgames",
        description="Play classic Windows PC-CDROM games on Linux.",
    )
    parser.add_argument(
        "--version", action="version", version=f"flashgames {__version__}"
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="log debug detail to the console"
    )
    subparsers = parser.add_subparsers(dest="command")

    doctor = subparsers.add_parser(
        "doctor", help="check whether this machine can run the games"
    )
    doctor.add_argument("--json", action="store_true", help="print the report as JSON")
    doctor.add_argument(
        "--usb-kit",
        metavar="DIR",
        help="path to a FlashGames USB kit, used as an offline package source",
    )
    doctor.set_defaults(func=_cmd_doctor)

    scan = subparsers.add_parser(
        "scan", help="analyse a disc and report whether it will play"
    )
    scan.add_argument(
        "path",
        nargs="?",
        help="mount point of the disc (default: look for a mounted disc)",
    )
    scan.add_argument(
        "--device",
        metavar="DEV",
        help="raw device or .iso to read the volume descriptor from, e.g. /dev/sr0",
    )
    scan.add_argument("--label", help="override the disc's volume label")
    scan.add_argument(
        "--deep",
        action="store_true",
        help="also sample raw sectors to look for deliberate damage (slow, ~2 min)",
    )
    scan.add_argument("--json", action="store_true", help="print the report as JSON")
    scan.add_argument(
        "--learn",
        action="store_true",
        help="record this disc's fingerprint and label into the title database",
    )
    scan.add_argument(
        "--title-id",
        metavar="ID",
        help="which title to record against (default: whichever one matched)",
    )
    scan.add_argument(
        "--into",
        metavar="FILE",
        help="database file --learn writes to (default: your personal overlay)",
    )
    scan.set_defaults(func=_cmd_scan)

    setup = subparsers.add_parser(
        "setup", help="install the software FlashGames needs (asks for your password)"
    )
    setup.add_argument(
        "--dry-run",
        action="store_true",
        help="show exactly what setup would run, without changing anything",
    )
    setup.add_argument(
        "--usb-kit",
        metavar="DIR",
        help="path to a FlashGames USB kit, used as an offline package source",
    )
    setup.add_argument(
        "--helper",
        metavar="PATH",
        help="override the path to the privileged helper (for development)",
    )
    setup.add_argument(
        "--yes",
        action="store_true",
        help="don't ask for confirmation before starting",
    )
    setup.set_defaults(func=_cmd_setup)

    shelf = subparsers.add_parser("shelf", help="list the games you've set up")
    shelf.add_argument("--json", action="store_true", help="print the shelf as JSON")
    shelf.set_defaults(func=_cmd_shelf)

    install = subparsers.add_parser(
        "install", help="install a game from its disc into its own Windows folder"
    )
    install.add_argument(
        "path", nargs="?", help="mount point of the disc (default: find one)"
    )
    install.add_argument("--device", metavar="DEV", help="e.g. /dev/sr0")
    install.add_argument(
        "--title-id", metavar="ID", help="force a title database entry"
    )
    install.add_argument(
        "--skip-runtimes",
        action="store_true",
        help="don't run the title's winetricks verbs",
    )
    install.set_defaults(func=_cmd_install)

    play = subparsers.add_parser("play", help="launch a game you've installed")
    play.add_argument("slug", help="which game (see `flashgames shelf`)")
    play.add_argument(
        "--debug", action="store_true", help="turn Wine's logging back on"
    )
    play.set_defaults(func=_cmd_play)

    rip = subparsers.add_parser("rip", help="copy a disc to an image file")
    rip.add_argument("--device", default="/dev/sr0", metavar="DEV")
    rip.add_argument("--output", metavar="FILE", help="where to write the .iso")
    rip.add_argument("--name", metavar="NAME", help="name for the image file")
    rip.set_defaults(func=_cmd_rip)

    vault = subparsers.add_parser("vault", help="list the disc images you've made")
    vault.set_defaults(func=_cmd_vault)

    burn = subparsers.add_parser("burn", help="write a disc image to a blank disc")
    burn.add_argument("image", help="the .iso to write")
    burn.add_argument("--device", default="/dev/sr0", metavar="DEV")
    burn.add_argument("--yes", action="store_true", help="don't ask first")
    burn.set_defaults(func=_cmd_burn)

    titles = subparsers.add_parser(
        "titles", help="list the bundled compatibility database"
    )
    titles.add_argument(
        "--json", action="store_true", help="print the database as JSON"
    )
    titles.set_defaults(func=_cmd_titles)

    return parser


# --------------------------------------------------------------------------- #
# doctor
# --------------------------------------------------------------------------- #


def _cmd_doctor(args: argparse.Namespace) -> int:
    from flashgames.probe.report import build_report, summarise

    report = build_report(usb_kit=args.usb_kit)

    if args.json:
        print(report.to_json())
    else:
        _print_system_report(report, summarise(report))

    return _EXIT_BLOCKED if report.verdict is Verdict.BLOCKED else _EXIT_OK


def _print_system_report(report: SystemReport, headline: str) -> None:
    print(f"FlashGames {report.app_version} — health check")
    print()
    for check in report.checks:
        print(f"  [{_STATUS_MARK[check.status]}] {check.label:<28} {check.detail}")
        if check.remediation and check.status is not Status.PASS:
            print(f"         → {check.remediation}")
    print()
    print(headline)
    if report.verdict is Verdict.BLOCKED:
        print("Run with --json and share the output if you'd like help.")


# --------------------------------------------------------------------------- #
# scan
# --------------------------------------------------------------------------- #


def _cmd_scan(args: argparse.Namespace) -> int:
    from flashgames.disc.scan import scan_disc
    from flashgames.disc.verdict import build_disc_report
    from flashgames.titledb.loader import load_bundled

    root = args.path or _find_mounted_disc()
    if root is None:
        print(
            "No mounted disc found. Insert a disc, or pass the folder it's mounted at.",
            file=sys.stderr,
        )
        return _EXIT_USAGE

    if not Path(root).is_dir():
        print(f"{root} is not a folder.", file=sys.stderr)
        return _EXIT_USAGE

    scan = scan_disc(root, device=args.device, volume_label=args.label, deep=args.deep)
    database = load_bundled()
    report = build_disc_report(scan, database=database)

    if args.json:
        print(report.to_json())
    else:
        _print_disc_report(report)

    if args.learn:
        return _learn(args, report, database)

    return _EXIT_OK


def _learn(
    args: argparse.Namespace,
    report: DiscReport,
    database: object,
) -> int:
    """Record the disc's match keys, per plan section 13 step 2."""
    from flashgames.core.paths import paths
    from flashgames.titledb.learn import learn_disc
    from flashgames.titledb.loader import TitleDatabase

    assert isinstance(database, TitleDatabase)

    title_id = args.title_id or report.title_id
    if title_id is None:
        print(file=sys.stderr)
        print(
            "Couldn't tell which title this disc belongs to, so there's nothing to "
            "record it against. Re-run with --title-id to say which one it is:",
            file=sys.stderr,
        )
        for title in sorted(database.titles, key=lambda t: t.name):
            print(f"  {title.id:<34} {title.name}", file=sys.stderr)
        return _EXIT_USAGE

    if database.by_id(title_id) is None and args.into is None:
        print(
            f"'{title_id}' isn't a title in the database. Check the spelling, or pass "
            "--into to start a new entry in your own overlay file.",
            file=sys.stderr,
        )
        return _EXIT_USAGE

    target = Path(args.into) if args.into else paths().titledb_cache
    outcome = learn_disc(report, path=target, title_id=title_id, database=database)

    print()
    print(f"  {outcome.describe()}")
    if outcome.changed:
        print(f"  Written to {target}")
    return _EXIT_OK


def _print_disc_report(report: DiscReport) -> None:
    scan = report.scan
    name = report.title_name or scan.volume_label or "Unknown disc"
    print(f"{name}")
    print(f"  {scan.file_count} files, {scan.total_bytes / 1_000_000:.0f} MB")
    print(f"  fingerprint: {scan.fingerprint}")
    if scan.autorun_target:
        print(f"  autorun runs: {scan.autorun_target}")
    print()
    print(f"  [{_PLAYABILITY_MARK[report.playability]}] {report.playability.summary}")
    print()
    print(_wrap(report.explanation, indent="  "))

    if report.findings:
        print()
        print("  What we found:")
        for finding in report.findings:
            print(f"    {finding.scheme} (confidence {finding.confidence:.0%})")
            for line in finding.evidence[:4]:
                print(f"      - {line}")

    if report.actions:
        from flashgames.disc.verdict import MAX_ACTIONS

        print()
        print("  Suggested next steps:")
        for action in report.actions[:MAX_ACTIONS]:
            print(f"    * {action.label}")
            if action.detail:
                print(f"      {action.detail}")


def _find_mounted_disc() -> str | None:
    """Look where GNOME auto-mounts removable media."""
    for base in (Path("/media"), Path("/run/media"), Path("/mnt")):
        if not base.is_dir():
            continue
        candidates = [base, *(p for p in base.iterdir() if p.is_dir())]
        for parent in candidates:
            try:
                entries = [p for p in parent.iterdir() if p.is_dir()]
            except OSError:
                continue
            for entry in entries:
                if (entry / "autorun.inf").exists():
                    return str(entry)
    return None


# --------------------------------------------------------------------------- #
# setup
# --------------------------------------------------------------------------- #


def _cmd_setup(args: argparse.Namespace) -> int:
    """Feature 2a from the terminal: compute a plan, then run the helper once."""
    import asyncio
    import getpass
    import os

    from flashgames.probe.report import build_report
    from flashgames.provision.invoke import format_event, run_plan
    from flashgames.provision.plan import compute_plan

    print("Checking what this computer already has…")
    report = build_report(usb_kit=args.usb_kit)

    try:
        user = getpass.getuser()
    except (KeyError, OSError):
        user = None
    groups = _current_groups()

    plan = compute_plan(report, usb_kit=args.usb_kit, user=user, groups=groups)

    if plan.is_empty:
        print("Everything setup needs is already installed. Nothing to do.")
        return _EXIT_OK

    print()
    print(f"Setup will do {len(plan.steps)} things:")
    for index, step in enumerate(plan.steps, 1):
        print(f"  {index}. {step.label}")
    for note in plan.notes:
        print(f"\n{_wrap(note)}")

    if args.dry_run:
        print()
        print("Dry run — showing the commands, changing nothing.")
    elif not args.yes:
        print()
        if os.geteuid() == 0:
            print("Note: running as root, so no password prompt will appear.")
        else:
            print("You'll be asked for your password once.")
        try:
            answer = input("Go ahead? [Y/n] ").strip().lower()
        except EOFError:
            answer = "n"
        if answer not in ("", "y", "yes"):
            print("Nothing was changed.")
            return _EXIT_OK

    print()
    outcome = asyncio.run(
        run_plan(
            plan,
            on_event=lambda event: _print_event(format_event(event)),
            helper=args.helper,
            privileged=not args.dry_run and os.geteuid() != 0,
            dry_run=args.dry_run,
        )
    )

    print()
    print(_wrap(outcome.message))
    return _EXIT_OK if outcome.ok else 1


def _print_event(line: str | None) -> None:
    if line is not None:
        print(line, flush=True)


def _current_groups() -> frozenset[str] | None:
    """This user's groups, or None when the platform can't say."""
    try:
        import grp
        import os

        names = {grp.getgrgid(gid).gr_name for gid in os.getgroups()}
    except (ImportError, OSError, KeyError):
        return None
    return frozenset(names)


# --------------------------------------------------------------------------- #
# shelf, install, play
# --------------------------------------------------------------------------- #

_BADGE_MARK = {
    "ready": "READY",
    "needs-a-fix": "FIX  ",
    "blocked": "BLOCK",
    "not-installed": "DISC ",
    "untested": "?    ",
}


def _open_catalog() -> Catalog:
    from flashgames.core.db import open_library
    from flashgames.core.paths import paths
    from flashgames.library.catalog import Catalog

    resolved = paths()
    resolved.ensure_dirs()
    return Catalog(open_library(resolved.database))


def _cmd_shelf(args: argparse.Namespace) -> int:
    from flashgames.library.catalog import summarise

    catalog = _open_catalog()
    games = catalog.list_games()

    if args.json:
        import json

        from flashgames.core.models import to_builtin

        print(json.dumps(to_builtin(games), indent=2))
        return _EXIT_OK

    if not games:
        print(summarise(games))
        return _EXIT_OK

    for game in games:
        mark = _BADGE_MARK.get(game.badge, "?    ")
        played = f"played {game.play_count}x" if game.play_count else "never played"
        print(f"  [{mark}] {game.title:<40} {played}")
        print(f"           {game.slug}")
    print()
    print(summarise(games))
    return _EXIT_OK


def _cmd_install(args: argparse.Namespace) -> int:
    """Scan a disc, build its prefix, run its installer, and shelve the result."""
    import asyncio

    from flashgames.core.models import Playability
    from flashgames.core.paths import paths
    from flashgames.disc.scan import scan_disc
    from flashgames.disc.verdict import build_disc_report
    from flashgames.library.catalog import slugify
    from flashgames.library.launcher import write_launchers
    from flashgames.prefix import dosdevices
    from flashgames.titledb.loader import load_bundled

    root = args.path or _find_mounted_disc()
    if root is None:
        print("No disc found. Put one in the drive and try again.", file=sys.stderr)
        return _EXIT_USAGE

    print("Looking at the disc…")
    scan = scan_disc(root, device=args.device)
    database = load_bundled()
    report = build_disc_report(scan, database=database)
    title = database.by_id(args.title_id) if args.title_id else None
    if args.title_id and title is None:
        print(f"'{args.title_id}' isn't in the database.", file=sys.stderr)
        return _EXIT_USAGE

    name = title.name if title else (report.title_name or scan.volume_label or "game")
    title_id = (title.id if title else report.title_id) or slugify(name)
    resolved_title = title or (database.by_id(title_id) if title_id else None)

    print(f"  {name} — {report.playability.summary}")

    if report.playability is Playability.RED:
        print()
        print(_wrap(report.explanation, indent="  "))
        print()
        print("FlashGames won't pretend this will work. Nothing was installed.")
        return _EXIT_OK

    # Add-ons install into the base game's prefix (DECISIONS.md section 4).
    group = database.prefix_group_for(resolved_title) if resolved_title else title_id
    prefix = paths().prefix_for(group)
    if resolved_title is not None and resolved_title.is_addon:
        print(f"  This is an add-on, so it goes into the {group} folder.")

    installer_name = scan.autorun_target or (
        scan.installers[0] if scan.installers else None
    )
    if installer_name is None:
        print("This disc has no installer on it.", file=sys.stderr)
        return _EXIT_USAGE

    print()
    outcome = asyncio.run(
        _install_flow(
            prefix=prefix,
            disc_root=Path(root),
            device=args.device,
            installer_name=installer_name,
            report=report,
            skip_runtimes=args.skip_runtimes,
        )
    )

    catalog = _open_catalog()
    game = catalog.register_from_report(
        report, slug=slugify(title_id), prefix_path=prefix
    )

    if not outcome.ok:
        print()
        print(_wrap(outcome.message))
        return 1

    catalog.set_install_location(
        game.slug,
        install_dir_win=outcome.install_dir_win or "",
        exe_path_win=outcome.exe_path_win or "",
    )
    refreshed = catalog.by_slug(game.slug)
    assert refreshed is not None
    virtual_desktop = resolved_title.wine.virtual_desktop if resolved_title else None
    launchers = write_launchers(refreshed, virtual_desktop=virtual_desktop)

    print()
    print(f"  Installed to {outcome.install_dir_win}")
    print(f"  Launch with: flashgames play {refreshed.slug}")
    print(f"  Also added to your applications menu ({launchers.desktop.name})")
    _ = dosdevices  # mapped inside _install_flow
    return _EXIT_OK


async def _install_flow(
    *,
    prefix: Path,
    disc_root: Path,
    device: str | None,
    installer_name: str,
    report: DiscReport,
    skip_runtimes: bool,
) -> InstallOutcome:
    from flashgames.library.installer import install_from_disc
    from flashgames.prefix import dosdevices
    from flashgames.prefix.manager import create_prefix
    from flashgames.prefix.tricks import install_verbs

    def progress(pct: int, message: str) -> None:
        print(f"  {message}", flush=True)

    await create_prefix(
        prefix,
        arch=report.wine_arch,
        windows_version=report.windows_version,
        on_progress=progress,
    )

    # The d:: half is what makes Wine call it a CD-ROM (plan 5.1).
    dosdevices.map_disc(prefix, mount_point=disc_root, device=device)

    if report.winetricks and not skip_runtimes:
        print("  Installing the extra Windows pieces this game needs…")
        await install_verbs(
            prefix, report.winetricks, arch=report.wine_arch, on_progress=progress
        )

    return await install_from_disc(
        prefix,
        disc_root / installer_name.replace("\\", "/"),
        arch=report.wine_arch,
        on_progress=progress,
    )


def _cmd_play(args: argparse.Namespace) -> int:
    import asyncio

    from flashgames.library.installer import launch_game

    catalog = _open_catalog()
    game = catalog.by_slug(args.slug)

    if game is None:
        print(f"No game called '{args.slug}'. Try `flashgames shelf`.", file=sys.stderr)
        return _EXIT_USAGE
    if not game.is_playable:
        print(
            f"{game.title} isn't installed yet. Put the disc in and run "
            f"`flashgames install`.",
            file=sys.stderr,
        )
        return _EXIT_USAGE

    assert game.exe_path_win is not None
    assert game.prefix_path is not None
    print(f"Starting {game.title}…")
    catalog.record_launch(game.slug)
    result = asyncio.run(
        launch_game(
            Path(game.prefix_path),
            game.exe_path_win,
            arch=game.wine_arch,
            debug=args.debug,
            slug=game.slug,
        )
    )
    if not result.ok:
        print(
            "The game closed unexpectedly. Run with --debug to see what Wine said.",
            file=sys.stderr,
        )
        return 1
    return _EXIT_OK


# --------------------------------------------------------------------------- #
# the Disc Vault
# --------------------------------------------------------------------------- #


def _cmd_rip(args: argparse.Namespace) -> int:
    import asyncio

    from flashgames.core.paths import paths
    from flashgames.disc.mount import current_mount_point
    from flashgames.imaging.rip import rip_disc

    resolved = paths()
    resolved.ensure_dirs()

    # Name the image after the disc's label while it is still mounted.
    label = args.name
    if label is None:
        mount_point = current_mount_point(args.device)
        label = mount_point.name if mount_point else "disc"

    output = Path(args.output) if args.output else resolved.isos / f"{label}.iso"
    if output.exists():
        print(
            f"{output} already exists. Delete it or pass --output to write elsewhere.",
            file=sys.stderr,
        )
        return _EXIT_USAGE

    print(f"Copying {args.device} to {output}")
    print("This takes a while — around 10 minutes for a full disc.")
    print()

    result = asyncio.run(
        rip_disc(
            args.device,
            output,
            on_progress=lambda pct, message: print(f"  {message}", flush=True),
        )
    )

    print()
    print(_wrap(result.describe()))
    if not result.ok:
        return 1

    catalog = _open_catalog()
    catalog.record_image(
        path=result.image,
        sha256=result.sha256,
        size_bytes=result.size_bytes,
        rip_errors=result.bad_areas,
        map_path=result.map_file,
    )
    print(f"  Saved to {result.image}")
    return _EXIT_OK


def _cmd_vault(args: argparse.Namespace) -> int:
    catalog = _open_catalog()
    images = catalog.list_images()

    if not images:
        print("No disc images yet. `flashgames rip` makes one.")
        return _EXIT_OK

    for row in images:
        size_mb = (row["size_bytes"] or 0) / 1_000_000
        errors = row["rip_errors"] or 0
        quality = "perfect" if errors == 0 else f"{errors} bad area(s)"
        print(f"  {Path(row['path']).name:<40} {size_mb:>7,.0f} MB  {quality}")
    return _EXIT_OK


def _cmd_burn(args: argparse.Namespace) -> int:
    import asyncio

    from flashgames.imaging.burn import burn_image, drive_capability

    image = Path(args.image)
    if not image.is_file():
        print(f"{image} isn't there.", file=sys.stderr)
        return _EXIT_USAGE

    capability = drive_capability()
    print(capability.describe())
    if not capability.can_burn:
        return 1

    if not args.yes:
        print()
        print(f"This will erase whatever is in {args.device} and write {image.name}.")
        try:
            answer = input("Go ahead? [y/N] ").strip().lower()
        except EOFError:
            answer = "n"
        if answer not in ("y", "yes"):
            print("Nothing was written.")
            return _EXIT_OK

    result = asyncio.run(
        burn_image(
            args.device,
            image,
            on_progress=lambda pct, message: print(f"  {message}", flush=True),
            capability=capability,
        )
    )
    print()
    print(_wrap(result.message))
    return _EXIT_OK if result.ok else 1


# --------------------------------------------------------------------------- #
# titles
# --------------------------------------------------------------------------- #


def _cmd_titles(args: argparse.Namespace) -> int:
    from flashgames.titledb.loader import load_bundled

    database = load_bundled()

    if args.json:
        import json

        from flashgames.core.models import to_builtin

        print(json.dumps(to_builtin(database.titles), indent=2))
        return _EXIT_OK

    print(f"{len(database.titles)} titles (database updated {database.updated})")
    print()
    for title in sorted(database.titles, key=lambda t: t.name):
        flags = []
        if title.is_addon:
            flags.append(f"add-on for {title.requires_base}")
        if title.drm_scheme:
            suffix = "" if title.drm_confirmed else ", expected"
            flags.append(f"{title.drm_scheme}{suffix}")
        if not title.verified:
            flags.append("unverified")
        note = f"  [{'; '.join(flags)}]" if flags else ""
        print(f"  {title.display_name}{note}")
        print(f"    prefix group: {database.prefix_group_for(title)}")
    return _EXIT_OK


# --------------------------------------------------------------------------- #


def _wrap(text: str, *, width: int = 78, indent: str = "") -> str:
    import textwrap

    if not text:
        return ""
    return "\n".join(
        textwrap.fill(
            paragraph,
            width=width,
            initial_indent=indent,
            subsequent_indent=indent,
        )
        for paragraph in text.split("\n")
    )


def _tolerate_legacy_console() -> None:
    """Never let an un-encodable character be the thing that kills the app.

    The report copy contains en dashes and arrows. A UTF-8 terminal renders them;
    a legacy code page would otherwise raise ``UnicodeEncodeError`` mid-report, so
    substitute rather than crash.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            # Exotic streams (pytest's capture, some pipes) may refuse.
            with contextlib.suppress(OSError, ValueError):
                reconfigure(errors="replace")


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    _tolerate_legacy_console()
    setup_logging(verbose=args.verbose)

    if not hasattr(args, "func"):
        parser.print_help()
        return _EXIT_USAGE

    func = args.func
    try:
        return int(func(args))
    except KeyboardInterrupt:
        print("\nStopped.", file=sys.stderr)
        return 130
    except Exception as exc:
        log = get_logger(__name__)
        log.exception("unhandled error in %s", getattr(args, "command", "command"))
        print(f"Something went wrong: {type(exc).__name__}: {exc}", file=sys.stderr)
        print(
            "The full details are in the log file. Run with -v to see them here.",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
