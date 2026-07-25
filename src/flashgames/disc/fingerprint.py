"""Stable disc identity.

Hashing 700 MB of disc takes minutes on a 2012 laptop, so identity comes from a
digest of the *listing* — every file's path and size — which reads in a second or
two and is stable across re-inserts.

**Deviation from the plan, deliberate:** plan section 4.2 folds the ISO9660 volume
label, volume set ID, creation timestamp and sector count into the ``fg1:`` hash.
Those four fields are only available when we can read raw sectors from
``/dev/sr0`` or an ISO; when all we have is an already auto-mounted directory they
are absent, so including them would make the same disc hash differently depending
on how it was accessed — and section 10 requires ``fg1:`` to be byte-stable. So
``fg1:`` covers the listing alone, and the PVD fields travel alongside it in
:class:`~flashgames.core.models.DiscScan` where the title matcher and the UI use
them. :func:`read_pvd` still parses all four.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import struct
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

from flashgames.core.log import get_logger
from flashgames.core.models import DiscFile

__all__ = [
    "FINGERPRINT_PREFIX",
    "PVD_OFFSET",
    "PvdInfo",
    "fingerprint",
    "iter_disc_files",
    "listing_lines",
    "parse_iso_datetime",
    "quick_fingerprint",
    "read_pvd",
]

log = get_logger(__name__)

FINGERPRINT_PREFIX = "fg1"

#: The Primary Volume Descriptor lives in sector 16 of an ISO9660 image.
PVD_OFFSET = 16 * 2048

# Field offsets within the 2048-byte PVD (ECMA-119 section 8.4).
_OFF_VOLUME_ID = 40
_OFF_VOLUME_SPACE = 80
_OFF_VOLUME_SET_ID = 190
_OFF_CREATED = 813


@dataclass(frozen=True, slots=True)
class PvdInfo:
    """The four ISO9660 fields worth knowing about a disc."""

    volume_label: str | None = None
    volume_set_id: str | None = None
    created_at_iso: str | None = None
    sector_count: int | None = None

    @property
    def size_bytes(self) -> int | None:
        return None if self.sector_count is None else self.sector_count * 2048


def _clean(raw: bytes) -> str | None:
    text = raw.decode("latin-1", "replace").strip().strip("\0").strip()
    return text or None


def parse_iso_datetime(raw: bytes) -> str | None:
    """Parse the 17-byte ISO9660 date/time field into an ISO-8601 string."""
    if len(raw) < 16:
        return None
    digits = raw[:16].decode("ascii", "replace")
    if not digits[:4].isdigit() or digits[:4] == "0000":
        return None
    try:
        year = int(digits[0:4])
        month = int(digits[4:6] or 1)
        day = int(digits[6:8] or 1)
        hour = int(digits[8:10] or 0)
        minute = int(digits[10:12] or 0)
        second = int(digits[12:14] or 0)
    except ValueError:
        return None

    offset = dt.UTC
    if len(raw) >= 17:
        # Final byte is a signed count of 15-minute steps from GMT.
        (steps,) = struct.unpack("<b", raw[16:17])
        if -48 <= steps <= 52:
            offset = dt.timezone(dt.timedelta(minutes=15 * steps))

    try:
        stamp = dt.datetime(year, month, day, hour, minute, second, tzinfo=offset)
    except ValueError:
        return None
    return stamp.isoformat()


def read_pvd(source: Path | str) -> PvdInfo | None:
    """Read the Primary Volume Descriptor from a device node or an ISO file.

    Returns None when the source is not readable or is not an ISO9660 volume —
    which is the normal case for an already-mounted directory.
    """
    path = Path(source)
    try:
        with path.open("rb") as handle:
            handle.seek(PVD_OFFSET)
            block = handle.read(2048)
    except OSError as exc:
        log.debug("cannot read PVD from %s: %s", path, exc)
        return None

    if len(block) < 883 or block[1:6] != b"CD001" or block[0] != 1:
        return None

    sector_count: int | None = None
    (little,) = struct.unpack_from("<I", block, _OFF_VOLUME_SPACE)
    if little:
        sector_count = little

    return PvdInfo(
        volume_label=_clean(block[_OFF_VOLUME_ID : _OFF_VOLUME_ID + 32]),
        volume_set_id=_clean(block[_OFF_VOLUME_SET_ID : _OFF_VOLUME_SET_ID + 128]),
        created_at_iso=parse_iso_datetime(block[_OFF_CREATED : _OFF_CREATED + 17]),
        sector_count=sector_count,
    )


def iter_disc_files(root: Path) -> Iterator[DiscFile]:
    """Walk ``root`` yielding every regular file as a relative, '/'-joined path.

    Symlinks are not followed: a Rock Ridge disc can contain them, and following
    them off the mount point would be both wrong and slow.
    """
    root = Path(root)
    stack = [root]
    while stack:
        current = stack.pop()
        try:
            entries = sorted(current.iterdir())
        except OSError as exc:
            log.debug("cannot list %s: %s", current, exc)
            continue
        for entry in entries:
            try:
                if entry.is_symlink():
                    continue
                if entry.is_dir():
                    stack.append(entry)
                    continue
                if not entry.is_file():
                    continue
                size = entry.stat().st_size
            except OSError as exc:
                log.debug("cannot stat %s: %s", entry, exc)
                continue
            relative = entry.relative_to(root).as_posix()
            yield DiscFile(path=relative, size=size)


def listing_lines(files: Iterable[DiscFile]) -> list[str]:
    """The canonical, sorted ``path|size`` lines that the digest is taken over.

    Paths are lowercased so that the same disc hashes identically whether it was
    mounted with Joliet, Rock Ridge or plain ISO9660 name mangling.
    """
    return sorted(f"{f.path.lower()}|{f.size}" for f in files)


def fingerprint(files: Iterable[DiscFile]) -> str:
    """``fg1:<sha256>`` over the canonical listing."""
    digest = hashlib.sha256()
    for line in listing_lines(files):
        digest.update(line.encode("utf-8"))
        digest.update(b"\n")
    return f"{FINGERPRINT_PREFIX}:{digest.hexdigest()}"


def quick_fingerprint(volume_label: str | None, total_bytes: int) -> str:
    """A cheap identity for the disc-insert watcher (plan 5.4 step 2).

    Deliberately *not* interchangeable with :func:`fingerprint` — it carries its
    own ``fgq1:`` prefix so a quick match can never be mistaken for a full one.
    """
    digest = hashlib.sha256()
    digest.update((volume_label or "").lower().encode("utf-8"))
    digest.update(b"|")
    digest.update(str(total_bytes).encode("ascii"))
    return f"fgq1:{digest.hexdigest()}"
