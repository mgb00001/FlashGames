"""Playing from an ISO, and not leaking loop devices when something crashes.

Plan section 6.2. Mounting is a thin wrapper over :mod:`flashgames.disc.mount`; the
part worth its own module is the bookkeeping. A loop device that outlives the app is
invisible to the user and slowly fills ``/dev/loop*``, so every attachment is
recorded and orphans are cleaned up at startup.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from flashgames.core.log import get_logger
from flashgames.core.paths import paths
from flashgames.disc.mount import Mounted, loop_delete, mount_iso, release

__all__ = [
    "LoopRegistry",
    "MountedImage",
    "cleanup_orphans",
    "mounted_image",
]

log = get_logger(__name__)

#: Where attachments are recorded between runs.
REGISTRY_NAME = "loop-devices.json"


@dataclass(frozen=True, slots=True)
class MountedImage:
    """An ISO currently mounted and mapped."""

    image: Path
    mount_point: Path
    loop_device: Path


class LoopRegistry:
    """Remembers which loop devices we attached, so a crash doesn't leak them."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (paths().cache_dir / REGISTRY_NAME)

    def _load(self) -> dict[str, str]:
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return payload if isinstance(payload, dict) else {}

    def _save(self, entries: dict[str, str]) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(entries, indent=2), encoding="utf-8")
        except OSError as exc:
            log.debug("could not record loop devices: %s", exc)

    def add(self, device: Path, image: Path) -> None:
        entries = self._load()
        entries[str(device)] = str(image)
        self._save(entries)

    def remove(self, device: Path) -> None:
        entries = self._load()
        if entries.pop(str(device), None) is not None:
            self._save(entries)

    def entries(self) -> dict[str, str]:
        return self._load()


def cleanup_orphans(registry: LoopRegistry | None = None) -> list[str]:
    """Detach loop devices left over from a previous run.

    Called at startup. A device that no longer exists is simply forgotten; one that
    does is detached. Returns what was cleaned up, for the log.
    """
    store = registry or LoopRegistry()
    cleaned: list[str] = []
    for device, image in list(store.entries().items()):
        if not Path(device).exists():
            store.remove(Path(device))
            continue
        log.info("detaching leftover loop device %s (%s)", device, image)
        loop_delete(device)
        store.remove(Path(device))
        cleaned.append(device)
    return cleaned


@contextmanager
def mounted_image(
    image: Path, *, registry: LoopRegistry | None = None
) -> Iterator[MountedImage]:
    """Mount an ISO for the duration of the block, then release it.

    Use this rather than calling ``mount_iso`` directly: the context manager is what
    guarantees the loop device goes away even if the caller raises.
    """
    store = registry or LoopRegistry()
    mounted: Mounted = mount_iso(image)
    assert mounted.loop_device is not None
    store.add(mounted.loop_device, image)
    try:
        yield MountedImage(
            image=image,
            mount_point=mounted.mount_point,
            loop_device=mounted.loop_device,
        )
    finally:
        release(mounted)
        store.remove(mounted.loop_device)
