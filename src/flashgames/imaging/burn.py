"""Burning images back to disc, and making an image from a folder.

Plan section 6.3. The whole burner UI is gated on the drive actually being able to
write, read from ``/proc/sys/dev/cdrom/info`` — many E6430 units shipped a read-only
drive, and offering a Burn button that always fails is worse than not offering one.

Nothing here is exercised by CI. Burning is destructive to the media and needs a
blank in the tray, so plan section 10 makes it manual QA; the command construction
and the capability gate are unit-tested, the burn itself is not.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from flashgames.core.log import get_logger
from flashgames.core.runner import arun, run, which

__all__ = [
    "BurnCapability",
    "BurnResult",
    "blank_argv",
    "burn_argv",
    "drive_capability",
    "make_iso_argv",
    "parse_cdrom_info",
]

log = get_logger(__name__)

CDROM_INFO = "/proc/sys/dev/cdrom/info"

#: A DVD image is anything that will not fit on an 80-minute CD.
CD_CAPACITY = 700 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class BurnCapability:
    """What the drive can actually do."""

    can_write_cd: bool = False
    can_write_dvd: bool = False
    can_read_dvd: bool = False
    drive: str | None = None

    @property
    def can_burn(self) -> bool:
        return self.can_write_cd or self.can_write_dvd

    def describe(self) -> str:
        if not self.can_burn:
            return "This drive can read discs but not write them."
        kinds = []
        if self.can_write_cd:
            kinds.append("CDs")
        if self.can_write_dvd:
            kinds.append("DVDs")
        return f"This drive can write {' and '.join(kinds)}."


def parse_cdrom_info(text: str) -> BurnCapability:
    """Parse ``/proc/sys/dev/cdrom/info``.

    The file is column-oriented: one row per capability, one column per drive. Only
    the first drive's column is read, which is the right answer on every machine
    with a single optical drive.
    """
    values: dict[str, str] = {}
    drive: str | None = None
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, _, rest = line.partition(":")
        columns = rest.split()
        if not columns:
            continue
        key = key.strip()
        if key == "drive name":
            drive = columns[0]
        values[key] = columns[0]

    def flag(name: str) -> bool:
        return values.get(name, "0") == "1"

    return BurnCapability(
        can_write_cd=flag("Can write CD-R") or flag("Can write CD-RW"),
        can_write_dvd=flag("Can write DVD-R") or flag("Can write DVD-RAM"),
        can_read_dvd=flag("Can read DVD"),
        drive=drive,
    )


def drive_capability(path: str = CDROM_INFO) -> BurnCapability:
    """Read the drive's real capabilities, or an all-false answer if unknown."""
    try:
        return parse_cdrom_info(Path(path).read_text(encoding="utf-8"))
    except OSError:
        return BurnCapability()


@dataclass
class BurnResult:
    ok: bool
    message: str = ""
    verified: bool | None = None


def blank_argv(device: str) -> list[str]:
    """Erase a rewritable disc."""
    return ["wodim", "-v", f"dev={device}", "blank=fast"]


def burn_argv(device: str, image: Path, *, is_dvd: bool | None = None) -> list[str]:
    """The burn command for ``image``, chosen by media type.

    ``xorriso`` in cdrecord mode for CDs, ``growisofs`` for DVDs — the two tools the
    plan specifies, each used for what it is good at.
    """
    dvd = is_dvd if is_dvd is not None else _looks_like_dvd(image)
    if dvd:
        return ["growisofs", "-dvd-compat", "-Z", f"{device}={image}"]
    return [
        "xorriso",
        "-as",
        "cdrecord",
        "-v",
        f"dev={device}",
        "-eject",
        "-sao",
        str(image),
    ]


def make_iso_argv(
    source: Path, output: Path, *, label: str = "FLASHGAMES"
) -> list[str]:
    """Build an ISO from a folder, for people who already have game folders."""
    return [
        "xorriso",
        "-as",
        "mkisofs",
        "-J",
        "-R",
        "-V",
        _clean_label(label),
        "-o",
        str(output),
        str(source),
    ]


def _clean_label(label: str) -> str:
    """ISO9660 volume labels are at most 32 characters of a restricted set."""
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", label.strip().upper())
    return (cleaned or "FLASHGAMES")[:32]


def _looks_like_dvd(image: Path) -> bool:
    try:
        return image.stat().st_size > CD_CAPACITY
    except OSError:
        return False


async def burn_image(
    device: str,
    image: Path,
    *,
    on_progress: Callable[[int, str], None] | None = None,
    capability: BurnCapability | None = None,
    timeout: float | None = 7200.0,
) -> BurnResult:
    """Burn ``image`` to the disc in ``device``, refusing if the drive can't write."""
    caps = capability if capability is not None else drive_capability()
    if not caps.can_burn:
        return BurnResult(ok=False, message=caps.describe())

    if not image.is_file():
        return BurnResult(ok=False, message=f"{image.name} isn't there any more.")

    dvd = _looks_like_dvd(image)
    if dvd and not caps.can_write_dvd:
        return BurnResult(
            ok=False,
            message="This image needs a DVD, and this drive can only write CDs.",
        )
    if not dvd and not caps.can_write_cd:
        return BurnResult(ok=False, message="This drive can't write CDs.")

    argv = burn_argv(device, image, is_dvd=dvd)
    if which(argv[0]) is None:
        return BurnResult(
            ok=False,
            message=(
                "The disc-burning tool isn't installed yet. Run setup and it will "
                "install it for you."
            ),
        )

    if on_progress is not None:
        on_progress(0, "Burning — don't remove the disc…")

    def sink(line: str) -> None:
        if on_progress is None:
            return
        pct = _parse_burn_pct(line)
        if pct is not None:
            on_progress(pct, f"Burning — {pct}%")

    result = await arun(argv, on_stdout=sink, on_stderr=sink, timeout=timeout)

    if not result.ok:
        return BurnResult(ok=False, message=_burn_failure(result.output))

    if on_progress is not None:
        on_progress(100, "Burned.")
    return BurnResult(ok=True, message="The disc was written successfully.")


_PCT_LINE = re.compile(r"(\d{1,3}(?:\.\d+)?)%")


def _parse_burn_pct(line: str) -> int | None:
    match = _PCT_LINE.search(line)
    if match is None:
        return None
    try:
        return max(0, min(100, int(float(match.group(1)))))
    except ValueError:
        return None


def _burn_failure(output: str) -> str:
    lowered = output.lower()
    if "medium not present" in lowered or "no disk" in lowered:
        return "There's no blank disc in the drive."
    if "cannot blank" in lowered or "not erasable" in lowered:
        return "That disc has already been written and can't be erased."
    if "device or resource busy" in lowered:
        return "Something else is using the drive. Close it and try again."
    return "The disc couldn't be written. It may be the wrong type, or faulty."


def blank_disc(device: str) -> BurnResult:
    """Erase a rewritable disc, synchronously."""
    if which("wodim") is None:
        return BurnResult(ok=False, message="The disc-erasing tool isn't installed.")
    result = run(blank_argv(device), timeout=1800.0)
    if not result.ok:
        return BurnResult(ok=False, message=_burn_failure(result.output))
    return BurnResult(ok=True, message="The disc is blank again.")


def verify_burn(device: str, image: Path, *, expected_sha256: str) -> BurnResult:
    """Read the written disc back and compare it against the source image.

    Offered rather than automatic: it doubles the time (plan section 6.3).
    """
    from flashgames.imaging.rip import sha256_file

    size = image.stat().st_size
    try:
        with Path(device).open("rb") as handle:
            import hashlib

            digest = hashlib.sha256()
            remaining = size
            while remaining > 0:
                block = handle.read(min(1 << 20, remaining))
                if not block:
                    break
                digest.update(block)
                remaining -= len(block)
            actual = digest.hexdigest()
    except OSError as exc:
        return BurnResult(ok=False, message=f"Couldn't read the disc back: {exc}")

    _ = sha256_file
    if actual == expected_sha256:
        return BurnResult(
            ok=True, verified=True, message="Verified — the copy matches exactly."
        )
    return BurnResult(
        ok=False,
        verified=False,
        message=(
            "The disc was written but doesn't match the original. It may still work, "
            "but burning it again at a slower speed is worth trying."
        ),
    )
