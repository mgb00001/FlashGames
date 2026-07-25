"""Copying a disc to an ISO with ddrescue.

Plan section 6.1. Two passes, deliberately:

    ddrescue -b 2048 -n     …   pass 1: fast, grab everything readable
    ddrescue -b 2048 -d -r3 …   pass 2: direct, grind only on the damaged areas

Pass 1 finishes quickly on a healthy disc. Pass 2 only revisits what pass 1 could
not read, so a scratched disc spends its retries where they matter instead of
crawling the whole surface. The ``.map`` file makes the whole thing resumable after
a cancel, a crash or a closed laptop lid — it is kept alongside the ISO permanently,
not deleted on success.

Honesty matters here more than anywhere else in the app: a 99.7%% recovery is a
useful result and is reported as one, while a disc whose protection lives in
deliberately unreadable sectors is flagged *before* the rip starts, because a
backup of it will not satisfy the protection check no matter how clean the copy is.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from flashgames.core.log import get_logger
from flashgames.core.runner import CommandResult, arun, which

__all__ = [
    "PHYSICAL_PROTECTION_WARNING",
    "RipProgress",
    "RipResult",
    "parse_progress",
    "rip_disc",
    "sha256_file",
]

log = get_logger(__name__)

DDRESCUE = "ddrescue"
SECTOR = 2048

#: Shown before ripping a disc the Disc Doctor flagged as physically protected
#: (plan section 6.1).
PHYSICAL_PROTECTION_WARNING = (
    "This disc uses copy protection that lives in deliberately damaged sectors. A "
    "backup copy won't include them, so the game may still ask for the original "
    "disc. The copy is still worth having if the disc is scratched — it just won't "
    "get around the protection."
)

# ddrescue's status line, e.g.
#   rescued:   612 MB, tried: 0 B, bad-sector: 0 B, bad areas: 0, run time: 1m
_RESCUED = re.compile(r"rescued:\s*([\d.]+)\s*([kMGT]?B)", re.IGNORECASE)
_PCT = re.compile(r"pct rescued:\s*([\d.]+)", re.IGNORECASE)
_BAD_AREAS = re.compile(r"bad areas:\s*(\d+)", re.IGNORECASE)
_BAD_SECTOR = re.compile(r"bad-sector:\s*([\d.]+)\s*([kMGT]?B)", re.IGNORECASE)

_UNITS = {"b": 1, "kb": 1_000, "mb": 1_000_000, "gb": 1_000_000_000, "tb": 10**12}


@dataclass(frozen=True, slots=True)
class RipProgress:
    """One parsed status line from ddrescue."""

    rescued_bytes: int = 0
    pct: float | None = None
    bad_areas: int = 0
    bad_bytes: int = 0


@dataclass
class RipResult:
    """The outcome of a two-pass rip."""

    ok: bool
    image: Path
    map_file: Path
    size_bytes: int = 0
    sha256: str | None = None
    bad_areas: int = 0
    bad_bytes: int = 0
    pct_rescued: float = 0.0
    cancelled: bool = False
    message: str = ""

    @property
    def perfect(self) -> bool:
        return self.ok and self.bad_areas == 0 and self.bad_bytes == 0

    def describe(self) -> str:
        """The plain-English result the plan asks for."""
        if self.cancelled:
            return "Copy stopped. You can pick up where you left off later."
        if not self.ok:
            return self.message or "The copy didn't finish."
        if self.perfect:
            return "Recovered 100% — a perfect copy."
        sectors = max(1, self.bad_bytes // SECTOR)
        return (
            f"Recovered {self.pct_rescued:.1f}% — {sectors} unreadable "
            f"sector{'s' if sectors != 1 else ''}. The game may still work; try it."
        )


def parse_progress(line: str) -> RipProgress | None:
    """Parse a ddrescue status line, or return None if it isn't one."""
    rescued = _RESCUED.search(line)
    if rescued is None:
        return None
    pct_match = _PCT.search(line)
    bad_areas = _BAD_AREAS.search(line)
    bad_sector = _BAD_SECTOR.search(line)
    return RipProgress(
        rescued_bytes=_to_bytes(rescued.group(1), rescued.group(2)),
        pct=float(pct_match.group(1)) if pct_match else None,
        bad_areas=int(bad_areas.group(1)) if bad_areas else 0,
        bad_bytes=(
            _to_bytes(bad_sector.group(1), bad_sector.group(2)) if bad_sector else 0
        ),
    )


def _to_bytes(value: str, unit: str) -> int:
    try:
        return int(float(value) * _UNITS.get(unit.lower(), 1))
    except ValueError:
        return 0


def pass_one_argv(device: str, image: Path, map_file: Path) -> list[str]:
    """Fast first pass: no scraping, no retries."""
    return [DDRESCUE, "-b", str(SECTOR), "-n", "-v", device, str(image), str(map_file)]


def pass_two_argv(
    device: str, image: Path, map_file: Path, *, retries: int = 3
) -> list[str]:
    """Second pass: direct reads, retrying only the areas pass one could not get."""
    return [
        DDRESCUE,
        "-b",
        str(SECTOR),
        "-d",
        f"-r{retries}",
        "-v",
        device,
        str(image),
        str(map_file),
    ]


async def rip_disc(
    device: str,
    image: Path,
    *,
    map_file: Path | None = None,
    on_progress: Callable[[int, str], None] | None = None,
    unmount_first: bool = True,
    total_bytes: int | None = None,
    timeout: float | None = None,
) -> RipResult:
    """Copy ``device`` to ``image`` in two passes.

    The disc is unmounted first: reading the raw device while it is mounted gives
    inconsistent results (plan section 6.1).
    """
    if which(DDRESCUE) is None:
        return RipResult(
            ok=False,
            image=image,
            map_file=map_file or _default_map(image),
            message=(
                "The disc-copying tool isn't installed yet. Run setup and it will "
                "install it for you."
            ),
        )

    resolved_map = map_file or _default_map(image)
    image.parent.mkdir(parents=True, exist_ok=True)

    if unmount_first:
        from flashgames.disc.mount import MountError, unmount_device

        try:
            unmount_device(device)
        except MountError as exc:
            return RipResult(
                ok=False,
                image=image,
                map_file=resolved_map,
                message=str(exc),
            )

    latest = RipProgress()

    def make_sink(label: str, base: int, span: int) -> Callable[[str], None]:
        def sink(line: str) -> None:
            nonlocal latest
            parsed = parse_progress(line)
            if parsed is None:
                return
            latest = parsed
            if on_progress is None:
                return
            fraction = _fraction(parsed, total_bytes)
            pct = base + int(span * fraction)
            megabytes = parsed.rescued_bytes / 1_000_000
            on_progress(pct, f"{label} — {megabytes:,.0f} MB copied")

        return sink

    first = await arun(
        pass_one_argv(device, image, resolved_map),
        on_stdout=make_sink("Copying the disc", 0, 60),
        on_stderr=make_sink("Copying the disc", 0, 60),
        timeout=timeout,
    )
    if first.timed_out:
        return _cancelled(image, resolved_map)

    second = await arun(
        pass_two_argv(device, image, resolved_map),
        on_stdout=make_sink("Retrying the damaged parts", 60, 35),
        on_stderr=make_sink("Retrying the damaged parts", 60, 35),
        timeout=timeout,
    )
    if second.timed_out:
        return _cancelled(image, resolved_map)

    size = image.stat().st_size if image.exists() else 0
    if size == 0:
        return RipResult(
            ok=False,
            image=image,
            map_file=resolved_map,
            message=_rip_failure_message(second),
        )

    if on_progress is not None:
        on_progress(95, "Checking the copy…")
    digest = sha256_file(image)

    pct = latest.pct if latest.pct is not None else _pct_from_sizes(size, total_bytes)
    result = RipResult(
        ok=True,
        image=image,
        map_file=resolved_map,
        size_bytes=size,
        sha256=digest,
        bad_areas=latest.bad_areas,
        bad_bytes=latest.bad_bytes,
        pct_rescued=pct,
    )
    if on_progress is not None:
        on_progress(100, result.describe())
    log.info("ripped %s to %s (%s)", device, image, result.describe())
    return result


def _cancelled(image: Path, map_file: Path) -> RipResult:
    return RipResult(
        ok=False,
        image=image,
        map_file=map_file,
        cancelled=True,
        message=(
            "The copy was stopped. The progress so far is saved — starting again "
            "picks up where it left off rather than beginning from scratch."
        ),
    )


def _rip_failure_message(result: CommandResult) -> str:
    lowered = result.output.lower()
    if "no medium" in lowered or "no such device" in lowered:
        return "There's no disc in the drive."
    if "permission denied" in lowered:
        return (
            "FlashGames wasn't allowed to read the disc directly. Log out and back "
            "in — setup added you to the 'cdrom' group and that takes effect at the "
            "next login."
        )
    if "no space left" in lowered:
        return "There isn't enough free space for a copy of this disc."
    return "The disc couldn't be read at all. It may be too badly damaged, or blank."


def _fraction(progress: RipProgress, total_bytes: int | None) -> float:
    if progress.pct is not None:
        return max(0.0, min(1.0, progress.pct / 100))
    if total_bytes:
        return max(0.0, min(1.0, progress.rescued_bytes / total_bytes))
    return 0.0


def _pct_from_sizes(size: int, total_bytes: int | None) -> float:
    if not total_bytes:
        return 100.0
    return max(0.0, min(100.0, 100 * size / total_bytes))


def _default_map(image: Path) -> Path:
    return image.with_suffix(image.suffix + ".map")


def sha256_file(path: Path, *, chunk: int = 1 << 20) -> str:
    """SHA-256 of a file, read in chunks so a 700 MB ISO doesn't land in RAM."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            block = handle.read(chunk)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()
