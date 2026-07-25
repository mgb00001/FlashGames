"""Walk a mounted disc and collect everything the detectors need.

One pass over the tree, then PE headers for a handful of interesting executables —
the autorun target, the installers, anything paired with a ``.icd``, and the three
largest ``.exe`` files. Reading every executable on a Sims disc would take longer
than the user is willing to wait, and adds nothing.
"""

from __future__ import annotations

import configparser
import re
from pathlib import Path

from flashgames.core.log import get_logger
from flashgames.core.models import DiscFile, DiscScan, PeInfo
from flashgames.disc.drm import ALL_SIGNATURES
from flashgames.disc.fingerprint import PvdInfo, fingerprint, iter_disc_files, read_pvd
from flashgames.disc.pe import read_pe

__all__ = [
    "INSTALLER_NAMES",
    "MAX_PE_READS",
    "parse_autorun",
    "probe_unreadable_sectors",
    "scan_disc",
]

log = get_logger(__name__)

INSTALLER_NAMES = frozenset(
    {
        "setup.exe",
        "install.exe",
        "setup32.exe",
        "setupx.exe",
        "instmsi.exe",
        "autorun.exe",
        "launcher.exe",
        "start.exe",
    }
)

_INSTALLER_PATTERN = re.compile(r"^(setup|install|instal|autorun)[\w\-]*\.exe$")

#: Cap on how many executables get their headers read.
MAX_PE_READS = 8


def parse_autorun(text: str) -> dict[str, str]:
    """Extract ``open`` / ``shellexecute`` / ``icon`` from an ``autorun.inf``.

    These files are frequently malformed — duplicate keys, BOMs, stray semicolons —
    so a failed parse falls back to a line scan rather than giving up.
    """
    wanted = ("open", "shellexecute", "icon", "label")
    values: dict[str, str] = {}

    # ConfigParser already lowercases option names, which is what we want here:
    # autorun.inf keys appear as OPEN=, Open= and open= in the wild.
    parser = configparser.ConfigParser(strict=False, interpolation=None)
    try:
        parser.read_string(text)
    except configparser.Error as exc:
        log.debug("autorun.inf did not parse cleanly: %s", exc)
    else:
        for section in parser.sections():
            if section.strip().lower() != "autorun":
                continue
            for key in wanted:
                if parser.has_option(section, key):
                    values.setdefault(key, parser.get(section, key).strip())

    if not values:
        for line in text.splitlines():
            key, _, value = line.partition("=")
            key = key.strip().lower()
            if key in wanted and value.strip():
                values.setdefault(key, value.strip())

    return values


def _autorun_command_to_path(command: str) -> str | None:
    """``.\\Game\\game.exe -window`` -> ``Game/game.exe``."""
    command = command.strip().strip('"')
    if not command:
        return None
    # Strip arguments: take everything up to the first executable extension.
    match = re.match(r"(?i)^(.*?\.(?:exe|com|bat|cmd))(?:\s|$)", command)
    target = match.group(1) if match else command.split()[0]
    target = target.replace("\\", "/").lstrip("./").lstrip("/")
    return target or None


def _resolve_on_disc(files: dict[str, str], candidate: str) -> str | None:
    """Case-insensitively resolve a disc-relative path to its real casing."""
    return files.get(candidate.lower())


def _pe_targets(
    files: tuple[DiscFile, ...],
    lookup: dict[str, str],
    autorun_target: str | None,
    installers: tuple[str, ...],
) -> list[str]:
    """Choose which executables are worth reading headers from."""
    targets: list[str] = []

    def add(path: str | None) -> None:
        if path and path not in targets:
            targets.append(path)

    add(autorun_target)
    for installer in installers:
        add(installer)

    # Any .exe with a same-named .icd — the SafeDisc structure.
    icd_stems = {
        f.path.lower().removesuffix(".icd")
        for f in files
        if f.path.lower().endswith(".icd")
    }
    for stem in sorted(icd_stems):
        add(_resolve_on_disc(lookup, f"{stem}.exe"))

    largest = sorted(
        (f for f in files if f.path.lower().endswith(".exe")),
        key=lambda f: (-f.size, f.path),
    )
    for entry in largest[:3]:
        add(entry.path)

    return targets[:MAX_PE_READS]


def probe_unreadable_sectors(
    device: Path | str, sector_count: int, *, samples: int = 200
) -> int:
    """Sparse raw-sector read to spot deliberately damaged regions (plan 4.2 step 7).

    Reads ``samples`` single sectors spread across the disc and counts the ones the
    drive refuses. A cluster of failures is strong evidence of physical protection —
    and a warning that ripping to ISO will not reproduce it. Returns the number of
    unreadable samples; 0 when the device can't be opened at all.
    """
    if sector_count <= 0 or samples <= 0:
        return 0
    step = max(sector_count // samples, 1)
    unreadable = 0
    try:
        with Path(device).open("rb") as handle:
            for sector in range(0, sector_count, step):
                try:
                    handle.seek(sector * 2048)
                    if len(handle.read(2048)) < 2048:
                        unreadable += 1
                except OSError:
                    unreadable += 1
    except OSError as exc:
        log.debug("raw sector probe unavailable on %s: %s", device, exc)
        return 0
    return unreadable


def scan_disc(
    root: Path | str,
    *,
    device: Path | str | None = None,
    volume_label: str | None = None,
    deep: bool = False,
) -> DiscScan:
    """Scan a mounted disc tree.

    ``root`` is the mount point. ``device`` is the raw device or ISO path, used for
    the ISO9660 volume descriptor and, with ``deep=True``, the damaged-sector
    probe. ``volume_label`` overrides what we read from the disc, for the case
    where only the auto-mount path is known.
    """
    root = Path(root)
    files = tuple(iter_disc_files(root))
    lookup = {f.path.lower(): f.path for f in files}

    pvd: PvdInfo | None = read_pvd(device) if device is not None else None
    label = (
        volume_label or (pvd.volume_label if pvd else None) or _label_from_path(root)
    )

    autorun_values: dict[str, str] = {}
    autorun_path = _resolve_on_disc(lookup, "autorun.inf")
    if autorun_path is not None:
        try:
            text = (root / autorun_path).read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            log.debug("cannot read autorun.inf: %s", exc)
        else:
            autorun_values = parse_autorun(text)

    autorun_command = autorun_values.get("open") or autorun_values.get("shellexecute")
    autorun_target: str | None = None
    if autorun_command:
        candidate = _autorun_command_to_path(autorun_command)
        if candidate:
            autorun_target = _resolve_on_disc(lookup, candidate) or candidate

    installers = tuple(
        f.path
        for f in files
        if (base := f.path.lower().rsplit("/", 1)[-1]) in INSTALLER_NAMES
        or _INSTALLER_PATTERN.match(base)
    )
    candidate_exes = tuple(
        f.path
        for f in sorted(files, key=lambda f: (-f.size, f.path))
        if f.path.lower().endswith(".exe")
    )

    # The volume label is looked for inside executables as evidence of an ordinary
    # disc check, so it joins the shared signature table for this scan only.
    signatures = dict(ALL_SIGNATURES)
    if label:
        signatures[f"label:{label.lower()}"] = label.encode("latin-1", "replace")

    pe_infos: list[PeInfo] = []
    for relative in _pe_targets(files, lookup, autorun_target, installers):
        absolute = root / relative
        if not absolute.exists():
            continue
        siblings = frozenset(
            entry.name.lower() for entry in absolute.parent.iterdir() if entry.is_file()
        )
        pe_infos.append(
            read_pe(
                absolute,
                siblings=siblings,
                signatures=signatures,
                relative_path=relative,
            )
        )

    unreadable = 0
    if deep and device is not None and pvd and pvd.sector_count:
        unreadable = probe_unreadable_sectors(device, pvd.sector_count)

    return DiscScan(
        root=str(root),
        fingerprint=fingerprint(files),
        volume_label=label,
        volume_set_id=pvd.volume_set_id if pvd else None,
        created_at_iso=pvd.created_at_iso if pvd else None,
        sector_count=pvd.sector_count if pvd else None,
        file_count=len(files),
        total_bytes=sum(f.size for f in files),
        files=files,
        autorun_target=autorun_target,
        autorun_icon=autorun_values.get("icon"),
        installers=installers,
        candidate_exes=candidate_exes,
        pe=tuple(pe_infos),
        unreadable_regions=unreadable,
        deep_probe_ran=bool(deep and device is not None),
    )


def _label_from_path(root: Path) -> str | None:
    """GNOME auto-mounts at ``/media/$USER/<LABEL>``, so the basename is the label."""
    name = root.name.strip()
    return name or None
