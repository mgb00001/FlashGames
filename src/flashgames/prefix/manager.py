"""Creating, repairing and destroying Wine prefixes.

Design principle 4 is per-game isolation, refined by DECISIONS.md section 4: the
unit of isolation is the *game family*, because an expansion pack installed into an
empty prefix has nothing to extend. So the Sims 2 and its four add-ons share one
prefix, while Jazz Jackrabbit has its own and can be deleted without touching them.

``WINEARCH`` is fixed when the prefix is created and cannot be changed afterwards —
changing it means deleting and rebuilding — so it is recorded in the prefix itself
and in the library database.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from flashgames.core.log import get_logger
from flashgames.core.models import WindowsVersion, WineArch
from flashgames.core.paths import paths
from flashgames.core.runner import arun
from flashgames.prefix.env import wine_binary, wine_env
from flashgames.prefix.winecfg import apply_windows_version, read_windows_version

__all__ = [
    "PrefixInfo",
    "create_prefix",
    "destroy_prefix",
    "prefix_exists",
    "read_prefix_info",
    "repair_prefix",
]

log = get_logger(__name__)

#: Written alongside the prefix so its arch survives a database rebuild.
MARKER = ".flashgames-prefix"

#: wineboot on a cold prefix on the reference laptop takes a while; this is a
#: generous ceiling rather than an expectation.
BOOT_TIMEOUT = 600.0


@dataclass(frozen=True, slots=True)
class PrefixInfo:
    """What we know about an existing prefix."""

    path: Path
    arch: WineArch
    windows_version: WindowsVersion | None = None
    exists: bool = True

    @property
    def drive_c(self) -> Path:
        return self.path / "drive_c"

    @property
    def program_files(self) -> Path:
        """Where 32-bit programs land, which differs by prefix architecture."""
        if self.arch is WineArch.WIN64:
            return self.drive_c / "Program Files (x86)"
        return self.drive_c / "Program Files"


def prefix_exists(path: Path) -> bool:
    """A prefix is real once it has a system registry, not just a directory."""
    return (path / "system.reg").is_file()


def read_prefix_info(path: Path) -> PrefixInfo | None:
    """Inspect an existing prefix, or return None when there isn't one."""
    if not prefix_exists(path):
        return None
    arch = _read_arch(path)
    return PrefixInfo(path=path, arch=arch, windows_version=None)


def _read_arch(path: Path) -> WineArch:
    """Recover the prefix's architecture from our marker, then from Wine's layout."""
    marker = path / MARKER
    try:
        recorded = marker.read_text(encoding="utf-8").strip()
        return WineArch(recorded)
    except (OSError, ValueError):
        pass
    # A win64 prefix is the one with a syswow64 directory beside system32.
    if (path / "drive_c" / "windows" / "syswow64").is_dir():
        return WineArch.WIN64
    return WineArch.WIN32


async def create_prefix(
    path: Path,
    *,
    arch: WineArch = WineArch.WIN32,
    windows_version: WindowsVersion | None = WindowsVersion.XP,
    on_progress: Callable[[int, str], None] | None = None,
    timeout: float = BOOT_TIMEOUT,
) -> PrefixInfo:
    """Create a prefix at ``path`` and set its Windows version.

    Idempotent: an existing prefix is left in place and only its Windows version is
    re-applied, so re-running setup after an interrupted install is safe.

    Defaults to ``win32`` per plan section 5.1 — many 32-bit installers and disc
    checks from this era misbehave in a win64 prefix.
    """
    path.parent.mkdir(parents=True, exist_ok=True)

    if prefix_exists(path):
        existing = _read_arch(path)
        if existing is not arch:
            # Silently using the wrong arch would produce a baffling failure later.
            log.warning(
                "prefix %s is %s, not the requested %s; keeping the existing one",
                path,
                existing.value,
                arch.value,
            )
        arch = existing
        if on_progress is not None:
            on_progress(50, "Using the Windows folder that's already set up…")
    else:
        if on_progress is not None:
            on_progress(10, "Creating a private Windows folder for this game…")
        binary = wine_binary()
        env = wine_env(path, arch=arch)
        result = await arun([binary, "wineboot", "--init"], env=env, timeout=timeout)
        if not prefix_exists(path):
            detail = (result.stderr or result.stdout).strip()[:300]
            msg = f"wineboot did not create a prefix at {path}: {detail}"
            raise RuntimeError(msg)
        _write_marker(path, arch)

    if windows_version is not None:
        if on_progress is not None:
            on_progress(80, "Telling it which Windows version to pretend to be…")
        apply_windows_version(path, windows_version, env=wine_env(path, arch=arch))

    if on_progress is not None:
        on_progress(100, "Ready.")

    return PrefixInfo(path=path, arch=arch, windows_version=windows_version)


def _write_marker(path: Path, arch: WineArch) -> None:
    try:
        (path / MARKER).write_text(f"{arch.value}\n", encoding="utf-8")
    except OSError as exc:  # not fatal, the layout check is the fallback
        log.debug("could not write prefix marker: %s", exc)


async def verify_prefix(
    path: Path, expected: WindowsVersion | None = None
) -> WindowsVersion | None:
    """Read back the prefix's Windows version, warning when it isn't what we set."""
    actual = read_windows_version(path)
    if expected is not None and actual is not expected:
        log.warning(
            "prefix %s reports %s, expected %s",
            path,
            actual.value if actual else "nothing",
            expected.value,
        )
    return actual


def destroy_prefix(path: Path) -> bool:
    """Delete a prefix completely. Returns whether anything was removed.

    Guarded against deleting something that is not ours: the path must be inside
    the app's prefixes directory. A bug that passed ``Path.home()`` here would
    otherwise be catastrophic.
    """
    root = paths().prefixes.resolve()
    try:
        target = path.resolve()
    except OSError:
        return False

    if not target.is_relative_to(root):
        msg = f"refusing to delete {target}, which is outside {root}"
        raise ValueError(msg)
    if target == root:
        msg = "refusing to delete the prefixes directory itself"
        raise ValueError(msg)
    if not target.exists():
        return False

    shutil.rmtree(target)
    log.info("deleted prefix %s", target)
    return True


async def repair_prefix(
    path: Path,
    *,
    arch: WineArch = WineArch.WIN32,
    windows_version: WindowsVersion | None = WindowsVersion.XP,
    on_progress: Callable[[int, str], None] | None = None,
) -> PrefixInfo:
    """Delete and rebuild a prefix from scratch.

    This is the "my game stopped working" button. It throws away the Windows
    folder, not the disc or the ISO, so the game can be reinstalled into a clean
    prefix without touching anything else on the shelf.
    """
    if on_progress is not None:
        on_progress(5, "Clearing out the old Windows folder…")
    destroy_prefix(path)
    return await create_prefix(
        path,
        arch=arch,
        windows_version=windows_version,
        on_progress=on_progress,
    )
