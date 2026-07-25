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

from flashgames import __version__
from flashgames.core.log import get_logger, setup_logging
from flashgames.core.models import (
    DiscReport,
    Playability,
    Status,
    SystemReport,
    Verdict,
)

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
    scan.set_defaults(func=_cmd_scan)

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
    report = build_disc_report(scan, database=load_bundled())

    if args.json:
        print(report.to_json())
    else:
        _print_disc_report(report)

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
