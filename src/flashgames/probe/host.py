"""The seam between the probes and the machine.

Probes never call ``open()``, ``subprocess`` or ``shutil`` directly — they ask a
``Host``. :class:`RealHost` talks to the running system; the test suite supplies a
fixture-backed host, which is what makes the probe layer testable on a machine
that is neither Linux nor equipped with a DVD drive.
"""

from __future__ import annotations

import glob as _glob
import os
import platform
import shutil
import urllib.error
import urllib.request
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable

from flashgames.core.log import get_logger
from flashgames.core.runner import CommandResult, run, which

__all__ = ["DiskUsage", "Host", "RealHost", "default_host"]

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class DiskUsage:
    total: int
    used: int
    free: int

    @property
    def free_gb(self) -> float:
        return self.free / 1_000_000_000


@runtime_checkable
class Host(Protocol):
    """Everything a probe is allowed to ask about the machine."""

    @property
    def system(self) -> str:
        """``platform.system()`` — "Linux", "Windows", "Darwin"."""

    def read_text(self, path: str) -> str | None:
        """File contents, or None if missing/unreadable."""

    def run(self, argv: Sequence[str], *, timeout: float = 10.0) -> CommandResult: ...

    def which(self, name: str) -> str | None: ...

    def disk_usage(self, path: str) -> DiskUsage | None: ...

    def glob(self, pattern: str) -> list[str]: ...

    def env(self, name: str, default: str = "") -> str: ...

    def http_head(self, url: str, *, timeout: float = 3.0) -> int | None:
        """HTTP status of a HEAD request, or None if unreachable."""


class RealHost:
    """Talks to the machine this process is running on."""

    @property
    def system(self) -> str:
        return platform.system()

    def read_text(self, path: str) -> str | None:
        try:
            return Path(path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None

    def run(self, argv: Sequence[str], *, timeout: float = 10.0) -> CommandResult:
        return run(argv, timeout=timeout)

    def which(self, name: str) -> str | None:
        return which(name)

    def disk_usage(self, path: str) -> DiskUsage | None:
        target = Path(path)
        # The install root may not exist yet on a fresh machine; walk up to the
        # nearest existing ancestor, which is on the same filesystem.
        while not target.exists() and target != target.parent:
            target = target.parent
        try:
            usage = shutil.disk_usage(target)
        except OSError as exc:
            log.debug("disk_usage(%s) failed: %s", path, exc)
            return None
        return DiskUsage(total=usage.total, used=usage.used, free=usage.free)

    def glob(self, pattern: str) -> list[str]:
        return sorted(_glob.glob(pattern))  # noqa: PTH207 - pattern may be absolute

    def env(self, name: str, default: str = "") -> str:
        return os.environ.get(name, default)

    def http_head(self, url: str, *, timeout: float = 3.0) -> int | None:
        request = urllib.request.Request(url, method="HEAD")  # noqa: S310 - fixed https URL
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
                return int(response.status)
        except urllib.error.HTTPError as exc:
            return int(exc.code)
        except (urllib.error.URLError, OSError, ValueError) as exc:
            log.debug("HEAD %s failed: %s", url, exc)
            return None


def default_host() -> Host:
    return RealHost()
