"""Mounting discs and ISOs without ever asking for a password.

``udisksctl`` is why udisks2 is a hard dependency: polkit already grants the active
local session the right to mount removable media, so none of this needs root. If
you find yourself reaching for ``sudo mount`` here, something has gone wrong —
CLAUDE.md lists that as a gotcha for a reason.

Everything in this module is read-only by design. A disc is mounted ``-r`` and an
ISO is looped ``-r``, because nothing FlashGames does should be capable of writing
to the user's media.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from flashgames.core.log import get_logger
from flashgames.core.runner import CommandResult, run, which

__all__ = [
    "DEFAULT_DEVICE",
    "MountError",
    "Mounted",
    "find_mounted_disc",
    "loop_delete",
    "loop_setup",
    "mount_device",
    "optical_devices",
    "unmount_device",
]

log = get_logger(__name__)

DEFAULT_DEVICE = "/dev/sr0"

UDISKSCTL = "udisksctl"

# "Mounted /dev/sr0 at /media/mark/GAMEDISC" — udisks2 has used both this and a
# quoted form over the years, so accept either.
_MOUNTED_AT = re.compile(r"\bat\s+`?'?(?P<path>/[^\s'`.]+)'?\.?\s*$")

# "Mapped file /path/game.iso as /dev/loop7."
_MAPPED_AS = re.compile(r"\bas\s+`?'?(?P<device>/dev/loop\d+)'?\.?")


class MountError(RuntimeError):
    """A mount, unmount or loop operation failed. Carries a plain-English hint."""

    def __init__(self, message: str, *, hint: str | None = None) -> None:
        super().__init__(message)
        self.hint = hint


@dataclass(frozen=True, slots=True)
class Mounted:
    """A mounted disc: where it is, and what backs it."""

    mount_point: Path
    device: Path
    loop_device: Path | None = None
    was_already_mounted: bool = False

    @property
    def is_iso(self) -> bool:
        return self.loop_device is not None


def _require_udisksctl() -> str:
    found = which(UDISKSCTL)
    if found is None:
        msg = "udisksctl is not installed"
        raise MountError(
            msg,
            hint=(
                "FlashGames needs udisks2 to read discs without a password. Run "
                "setup, which installs it."
            ),
        )
    return found


def optical_devices() -> list[str]:
    """Every ``/dev/sr*`` node present, in order."""
    return sorted(str(p) for p in Path("/dev").glob("sr[0-9]*"))


def current_mount_point(device: str | Path) -> Path | None:
    """Where ``device`` is mounted right now, from /proc/self/mounts."""
    target = str(device)
    try:
        table = Path("/proc/self/mounts").read_text(encoding="utf-8")
    except OSError:
        return None
    for line in table.splitlines():
        fields = line.split()
        if len(fields) >= 2 and fields[0] == target:
            # /proc escapes spaces as \040.
            return Path(fields[1].replace("\\040", " "))
    return None


def mount_device(device: str | Path = DEFAULT_DEVICE) -> Mounted:
    """Mount ``device`` read-only, reusing GNOME's automount when it got there first.

    Plan section 4.2 step 2: prefer the existing mount at ``/media/$USER/<LABEL>``,
    otherwise ``udisksctl mount``.
    """
    existing = current_mount_point(device)
    if existing is not None:
        return Mounted(
            mount_point=existing, device=Path(device), was_already_mounted=True
        )

    binary = _require_udisksctl()
    result = run([binary, "mount", "-b", str(device), "--options", "ro"], timeout=60.0)
    if not result.ok:
        # Some filesystems reject an explicit ro option; discs are read-only anyway.
        result = run([binary, "mount", "-b", str(device)], timeout=60.0)

    if not result.ok:
        raise MountError(
            _clean(result.output) or f"could not mount {device}",
            hint=_mount_hint(result),
        )

    mount_point = _parse_mount_point(result.output) or current_mount_point(device)
    if mount_point is None:
        msg = f"mounted {device} but could not tell where"
        raise MountError(msg, hint="Try ejecting the disc and putting it back in.")

    log.info("mounted %s at %s", device, mount_point)
    return Mounted(mount_point=mount_point, device=Path(device))


def _mount_hint(result: CommandResult) -> str:
    lowered = result.output.lower()
    if "no media" in lowered or "not ready" in lowered:
        return "There's no disc in the drive, or it hasn't finished spinning up."
    if "not authorized" in lowered:
        return (
            "The system wouldn't allow the disc to be mounted. Logging out and back "
            "in usually fixes this."
        )
    if "unknown filesystem" in lowered:
        return (
            "This disc isn't a data disc — an audio CD or a blank, most likely. "
            "FlashGames can only read game discs."
        )
    return "Try ejecting the disc and putting it back in."


def unmount_device(device: str | Path = DEFAULT_DEVICE) -> bool:
    """Unmount ``device``. Returns False when it was not mounted to begin with.

    Needed before ripping: reading the raw device while it is mounted gives
    inconsistent results (plan section 6.1).
    """
    if current_mount_point(device) is None:
        return False
    binary = _require_udisksctl()
    result = run([binary, "unmount", "-b", str(device)], timeout=60.0)
    if not result.ok:
        raise MountError(
            _clean(result.output) or f"could not unmount {device}",
            hint=(
                "Close anything that might be reading the disc — a file manager "
                "window is the usual culprit — and try again."
            ),
        )
    return True


def loop_setup(image: Path | str, *, read_only: bool = True) -> Path:
    """Attach ``image`` to a loop device via udisks2 and return the device path."""
    path = Path(image)
    if not path.is_file():
        msg = f"{path} does not exist"
        raise MountError(msg, hint="The disc image may have been moved or deleted.")

    binary = _require_udisksctl()
    argv = [binary, "loop-setup", "-f", str(path)]
    if read_only:
        argv.insert(2, "-r")

    result = run(argv, timeout=60.0)
    if not result.ok:
        raise MountError(
            _clean(result.output) or f"could not open {path}",
            hint="The disc image may be corrupt or still being written.",
        )

    match = _MAPPED_AS.search(result.output)
    if match is None:
        msg = f"udisksctl did not report a loop device for {path}"
        raise MountError(msg)
    device = Path(match.group("device"))
    log.info("looped %s as %s", path, device)
    return device


def loop_delete(device: Path | str) -> None:
    """Detach a loop device. Quiet when it is already gone."""
    binary = which(UDISKSCTL)
    if binary is None:
        return
    run([binary, "loop-delete", "-b", str(device)], timeout=60.0)


def mount_iso(image: Path | str) -> Mounted:
    """Loop-mount an ISO read-only, returning both the mount point and loop device."""
    device = loop_setup(image, read_only=True)
    try:
        mounted = mount_device(device)
    except MountError:
        loop_delete(device)
        raise
    return Mounted(
        mount_point=mounted.mount_point,
        device=Path(device),
        loop_device=Path(device),
    )


def release(mounted: Mounted) -> None:
    """Undo :func:`mount_iso` / :func:`mount_device`, leaving no loop device behind.

    A disc GNOME had already mounted is left alone — unmounting something the user
    mounted themselves would be rude and surprising.
    """
    if mounted.was_already_mounted and mounted.loop_device is None:
        return
    try:
        unmount_device(mounted.device)
    except MountError as exc:
        log.warning("could not unmount %s: %s", mounted.device, exc)
    if mounted.loop_device is not None:
        loop_delete(mounted.loop_device)


def find_mounted_disc() -> Path | None:
    """A mounted data disc, identified by having an autorun.inf at its root."""
    for device in optical_devices():
        point = current_mount_point(device)
        if point is not None and (point / "autorun.inf").exists():
            return point
    for base in (Path("/media"), Path("/run/media"), Path("/mnt")):
        if not base.is_dir():
            continue
        for parent in (base, *(p for p in base.iterdir() if p.is_dir())):
            try:
                entries = [p for p in parent.iterdir() if p.is_dir()]
            except OSError:
                continue
            for entry in entries:
                if (entry / "autorun.inf").exists():
                    return entry
    return None


def _parse_mount_point(output: str) -> Path | None:
    for line in output.splitlines():
        match = _MOUNTED_AT.search(line.strip())
        if match:
            return Path(match.group("path"))
    return None


def _clean(text: str) -> str:
    """First useful line of a udisksctl error, without its Python-style prefix."""
    for line in text.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped.removeprefix("Error mounting ").removeprefix("Error: ")
    return ""
