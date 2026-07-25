"""Installing a game from its disc into a prefix, and launching it afterwards.

Plan section 5.2. The awkward part is finding out *where* the installer put the
game: Windows installers do not report it, and the user picks the directory in a
dialog we are not driving. Two strategies, in order of reliability:

1. **The uninstall registry key.** A well-behaved installer writes
   ``InstallLocation`` under ``HKLM\\...\\Uninstall\\<key>``. When it is there it is
   authoritative.
2. **Diffing ``drive_c``.** Snapshot the directory tree before and after; whatever
   appeared under Program Files is the game. Crude, but it works for the installers
   that skip step 1 — which, in 2004, is a lot of them.

The install itself is *not* unattended. These are consumer installers with EULA
screens and directory pickers; pretending otherwise produces a hang rather than an
install. FlashGames runs the installer, tells the user plainly that a Windows
installer is about to appear, and waits for it.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from flashgames.core.log import get_logger
from flashgames.core.models import WineArch
from flashgames.core.runner import CommandResult, arun, run
from flashgames.prefix.env import wine_binary, wine_env

__all__ = [
    "InstallOutcome",
    "find_installed_game",
    "install_from_disc",
    "launch_game",
    "snapshot_tree",
]

log = get_logger(__name__)

UNINSTALL_KEYS = (
    r"HKLM\Software\Microsoft\Windows\CurrentVersion\Uninstall",
    r"HKLM\Software\Wow6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
)

#: Executables that are never the game itself.
NOT_THE_GAME = (
    "unins",
    "setup",
    "install",
    "config",
    "readme",
    "register",
    "ereg",
    "dxsetup",
    "vcredist",
    "directx",
    "autorun",
    "crashreport",
    "eauninstall",
)


@dataclass
class InstallOutcome:
    """What the install produced."""

    ok: bool
    install_dir_win: str | None = None
    install_dir: Path | None = None
    exe_path_win: str | None = None
    exe_path: Path | None = None
    message: str = ""
    new_paths: list[Path] = field(default_factory=list)

    @property
    def located(self) -> bool:
        return self.exe_path_win is not None


def snapshot_tree(root: Path, *, max_depth: int = 3) -> set[Path]:
    """The set of directories under ``root``, to a shallow depth.

    Shallow on purpose: a full walk of a populated ``drive_c`` is slow on the
    reference laptop, and games install into a directory two or three levels down,
    not twelve.
    """
    found: set[Path] = set()
    if not root.is_dir():
        return found

    def walk(directory: Path, depth: int) -> None:
        if depth > max_depth:
            return
        try:
            entries = list(directory.iterdir())
        except OSError:
            return
        for entry in entries:
            if entry.is_dir() and not entry.is_symlink():
                found.add(entry)
                walk(entry, depth + 1)

    walk(root, 1)
    return found


def _program_files_dirs(prefix: Path, arch: WineArch) -> list[Path]:
    drive_c = prefix / "drive_c"
    candidates = [drive_c / "Program Files"]
    if arch is WineArch.WIN64:
        candidates.append(drive_c / "Program Files (x86)")
    return [c for c in candidates if c.is_dir()]


async def install_from_disc(
    prefix: Path,
    installer: Path,
    *,
    arch: WineArch = WineArch.WIN32,
    on_progress: Callable[[int, str], None] | None = None,
    timeout: float = 7200.0,
) -> InstallOutcome:
    """Run ``installer`` inside ``prefix`` and work out what it installed.

    ``timeout`` is deliberately generous — two hours — because the user is reading
    EULAs and choosing directories in a Windows dialog, and killing their install
    halfway through because a timer expired would be much worse than waiting.
    """
    if not installer.exists():
        return InstallOutcome(
            ok=False,
            message=(
                "Couldn't find the installer on the disc. It may not have finished "
                "being read — try ejecting it and putting it back in."
            ),
        )

    env = wine_env(prefix, arch=arch)
    before = snapshot_tree(prefix / "drive_c")

    if on_progress is not None:
        on_progress(
            10,
            "Starting the game's own installer. A Windows-style window will open — "
            "click through it as you would on Windows.",
        )

    result = await arun(
        [wine_binary(), str(installer)],
        env=env,
        cwd=str(installer.parent),
        timeout=timeout,
    )

    if result.timed_out:
        return InstallOutcome(
            ok=False,
            message=(
                "The installer was still running after two hours, so FlashGames "
                "stopped waiting. If it finished, the game may still work."
            ),
        )

    if on_progress is not None:
        on_progress(80, "Looking for where the game was installed…")

    after = snapshot_tree(prefix / "drive_c")
    new_paths = sorted(after - before)

    outcome = find_installed_game(prefix, arch=arch, new_paths=new_paths)
    outcome.new_paths = new_paths

    if not result.ok and not outcome.located:
        outcome.ok = False
        outcome.message = (
            "The installer didn't finish. If you cancelled it, that's fine — you can "
            "start again whenever you like."
        )
        return outcome

    if not outcome.located:
        outcome.ok = False
        outcome.message = (
            "The installer finished, but FlashGames couldn't tell where the game "
            "ended up. You can point it at the game's .exe yourself."
        )
        return outcome

    outcome.ok = True
    if on_progress is not None:
        on_progress(100, "Installed.")
    return outcome


def find_installed_game(
    prefix: Path,
    *,
    arch: WineArch = WineArch.WIN32,
    new_paths: Sequence[Path] | None = None,
) -> InstallOutcome:
    """Locate the installed game, by registry first and then by directory diff."""
    from_registry = _install_location_from_registry(prefix, arch=arch)
    if from_registry is not None:
        exe = _pick_executable(from_registry)
        if exe is not None:
            return InstallOutcome(
                ok=True,
                install_dir=from_registry,
                install_dir_win=to_windows_path(prefix, from_registry),
                exe_path=exe,
                exe_path_win=to_windows_path(prefix, exe),
                message="Found the game in the Windows registry.",
            )

    candidates = list(new_paths or [])
    if not candidates:
        for base in _program_files_dirs(prefix, arch):
            candidates.extend(p for p in base.iterdir() if p.is_dir())

    # Prefer the shallowest new directory under Program Files: that is the game's
    # own folder rather than one of its subdirectories.
    program_files = _program_files_dirs(prefix, arch)
    inside = [
        p for p in candidates if any(p.is_relative_to(base) for base in program_files)
    ]
    inside.sort(key=lambda p: (len(p.parts), str(p)))

    for directory in inside:
        exe = _pick_executable(directory)
        if exe is not None:
            return InstallOutcome(
                ok=True,
                install_dir=directory,
                install_dir_win=to_windows_path(prefix, directory),
                exe_path=exe,
                exe_path_win=to_windows_path(prefix, exe),
                message="Found the game by looking at what the installer added.",
            )

    return InstallOutcome(ok=False, message="Couldn't find an installed game.")


def _install_location_from_registry(prefix: Path, *, arch: WineArch) -> Path | None:
    """Read ``InstallLocation`` from the most recently written uninstall entry."""
    env = wine_env(prefix, arch=arch)
    try:
        binary = wine_binary()
    except Exception:
        return None

    for key in UNINSTALL_KEYS:
        result = run(
            [binary, "reg", "query", key, "/s", "/v", "InstallLocation"],
            env=env,
            timeout=120.0,
        )
        if not result.ok:
            continue
        for location in _parse_install_locations(result.output):
            resolved = from_windows_path(prefix, location)
            if resolved is not None and resolved.is_dir():
                return resolved
    return None


def _parse_install_locations(output: str) -> list[str]:
    locations: list[str] = []
    for line in output.splitlines():
        fields = line.split(maxsplit=2)
        if (
            len(fields) == 3
            and fields[0] == "InstallLocation"
            and fields[1].startswith("REG_")
        ):
            value = fields[2].strip()
            if value:
                locations.append(value)
    return locations


def _pick_executable(directory: Path) -> Path | None:
    """The most plausible game executable in ``directory``.

    Largest .exe that is not an uninstaller, a redistributable or a config tool —
    the game binary is almost always the biggest thing in its own folder.
    """
    if not directory.is_dir():
        return None
    candidates: list[Path] = []
    for depth in (directory, *(p for p in directory.iterdir() if p.is_dir())):
        try:
            candidates.extend(
                p for p in depth.iterdir() if p.is_file() and p.suffix.lower() == ".exe"
            )
        except OSError:
            continue

    real = [p for p in candidates if not _is_support_exe(p.name)]
    if not real:
        return None
    return max(real, key=lambda p: p.stat().st_size)


def _is_support_exe(name: str) -> bool:
    lowered = name.lower()
    return any(marker in lowered for marker in NOT_THE_GAME)


def to_windows_path(prefix: Path, path: Path) -> str:
    """``/…/drive_c/Program Files/Game`` -> ``C:\\Program Files\\Game``."""
    drive_c = prefix / "drive_c"
    try:
        relative = path.relative_to(drive_c)
    except ValueError:
        return str(path)
    return "C:\\" + str(relative).replace("/", "\\")


def from_windows_path(prefix: Path, windows_path: str) -> Path | None:
    """``C:\\Program Files\\Game`` -> the real path inside ``prefix``."""
    cleaned = windows_path.strip().strip('"')
    if len(cleaned) < 2 or cleaned[1] != ":":
        return None
    if cleaned[0].lower() != "c":
        # Anything not on C: is on the disc, not installed.
        return None
    remainder = cleaned[2:].lstrip("\\/").replace("\\", "/")
    return prefix / "drive_c" / remainder


async def launch_game(
    prefix: Path,
    exe_path_win: str,
    *,
    arch: WineArch = WineArch.WIN32,
    virtual_desktop: str | None = None,
    dll_overrides: dict[str, str] | None = None,
    debug: bool = False,
    slug: str = "game",
    timeout: float | None = None,
) -> CommandResult:
    """Run an installed game. Returns when the game exits.

    ``timeout`` defaults to None: a game runs for as long as somebody plays it, and
    a timer that kills it mid-session would be a bug, not a safeguard.
    """
    env = wine_env(prefix, arch=arch, debug=debug, overrides=dll_overrides)
    binary = wine_binary()

    if virtual_desktop:
        argv = [
            binary,
            "explorer",
            f"/desktop=flashgames-{slug},{virtual_desktop}",
            exe_path_win,
        ]
    else:
        argv = [binary, exe_path_win]

    log.info("launching %s", exe_path_win)
    return await arun(argv, env=env, cwd=str(prefix / "drive_c"), timeout=timeout)
