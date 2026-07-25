"""Mapping a disc into a prefix as a real CD-ROM drive.

Plan section 5.1 calls this "the detail that most guides get wrong", and it is worth
restating why. A prefix's ``dosdevices`` directory maps drive letters to Unix paths:

    d:   -> /media/mark/GAMEDISC      the mount point, so files can be read
    d::  -> /dev/sr0                  the *device node*, note the second colon

Without the ``d::`` entry Wine reports drive D: as ``DRIVE_FIXED``. A game that asks
Windows what kind of drive it is gets "hard disk", and a game that reads the volume
label or serial off the device gets nothing. Both are extremely common in disc-check
titles from this era, so the game refuses to start even though every file is
readable. With it, Wine reports ``DRIVE_CDROM`` and exposes the real label.

For an ISO, ``d::`` points at the loop device from ``udisksctl loop-setup`` — the
same mechanism, because to Wine a loop device backed by an ISO is indistinguishable
from a drive.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from flashgames.core.log import get_logger

__all__ = [
    "DEFAULT_LETTER",
    "DriveMapping",
    "list_mappings",
    "map_disc",
    "unmap_disc",
]

log = get_logger(__name__)

#: D: is the conventional first optical drive on Windows, and what autorun.inf and
#: most installers assume.
DEFAULT_LETTER = "d"

#: Letters Wine reserves. C: is the virtual system drive, Z: maps to /.
RESERVED = frozenset({"c", "z"})


@dataclass(frozen=True, slots=True)
class DriveMapping:
    """One drive letter's two symlinks."""

    letter: str
    mount_point: Path | None
    device: Path | None

    @property
    def is_cdrom(self) -> bool:
        """Only a mapping with the device link reads as an optical drive."""
        return self.device is not None

    @property
    def drive(self) -> str:
        return f"{self.letter.upper()}:"


def _dosdevices(prefix: Path) -> Path:
    return prefix / "dosdevices"


def _normalise(letter: str) -> str:
    value = letter.strip().rstrip(":").lower()
    if len(value) != 1 or not value.isalpha():
        msg = f"{letter!r} is not a drive letter"
        raise ValueError(msg)
    if value in RESERVED:
        msg = f"{value}: is reserved by Wine"
        raise ValueError(msg)
    return value


def _relink(link: Path, target: Path) -> None:
    """Replace ``link`` with a symlink to ``target``, like ``ln -sfn``.

    ``unlink`` first because ``symlink_to`` will not overwrite, and a stale link
    from a previous disc is the normal case rather than the exception.
    """
    link.parent.mkdir(parents=True, exist_ok=True)
    if link.is_symlink() or link.exists():
        link.unlink()
    link.symlink_to(target)


def map_disc(
    prefix: Path,
    *,
    mount_point: Path | str,
    device: Path | str | None = None,
    letter: str = DEFAULT_LETTER,
) -> DriveMapping:
    """Point ``letter`` at a mounted disc, and at its device node when known.

    ``device`` may be an optical device (``/dev/sr0``) or a loop device backing an
    ISO. Omitting it still gives the game its files, but the drive will look like a
    hard disk — so callers should pass it whenever they have it.
    """
    key = _normalise(letter)
    root = _dosdevices(prefix)
    mount = Path(mount_point)

    _relink(root / f"{key}:", mount)
    if device is not None:
        _relink(root / f"{key}::", Path(device))
        log.info("mapped %s: -> %s (device %s)", key.upper(), mount, device)
    else:
        # Leave no stale device link pointing at the previous disc's drive.
        stale = root / f"{key}::"
        if stale.is_symlink():
            stale.unlink()
        log.warning(
            "mapped %s: -> %s without a device node; Wine will treat it as a hard "
            "disk and disc checks may fail",
            key.upper(),
            mount,
        )

    return DriveMapping(
        letter=key,
        mount_point=mount,
        device=Path(device) if device is not None else None,
    )


def unmap_disc(prefix: Path, letter: str = DEFAULT_LETTER) -> None:
    """Remove both links for ``letter``. Safe when they are already gone."""
    key = _normalise(letter)
    root = _dosdevices(prefix)
    for name in (f"{key}:", f"{key}::"):
        link = root / name
        if link.is_symlink() or link.exists():
            link.unlink()


def list_mappings(prefix: Path) -> list[DriveMapping]:
    """Every drive letter currently mapped in ``prefix``, sorted by letter."""
    root = _dosdevices(prefix)
    if not root.is_dir():
        return []

    mounts: dict[str, Path] = {}
    devices: dict[str, Path] = {}
    for entry in root.iterdir():
        name = entry.name
        if not entry.is_symlink():
            continue
        target = Path(entry.readlink())
        if name.endswith("::") and len(name) == 3:
            devices[name[0].lower()] = target
        elif name.endswith(":") and len(name) == 2:
            mounts[name[0].lower()] = target

    letters = sorted(set(mounts) | set(devices))
    return [
        DriveMapping(letter=key, mount_point=mounts.get(key), device=devices.get(key))
        for key in letters
    ]


def find_free_letter(prefix: Path, *, preferred: str = DEFAULT_LETTER) -> str:
    """A drive letter not currently in use, preferring D:."""
    taken = {m.letter for m in list_mappings(prefix)}
    candidate = _normalise(preferred)
    if candidate not in taken:
        return candidate
    for code in range(ord("d"), ord("z")):
        key = chr(code)
        if key not in RESERVED and key not in taken:
            return key
    msg = "no free drive letters in this prefix"
    raise RuntimeError(msg)
