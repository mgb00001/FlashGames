"""The environment every Wine invocation runs in.

Kept in its own module so ``manager``, ``winecfg``, ``tricks`` and ``dosdevices``
can all share it without importing each other.
"""

from __future__ import annotations

import os
from pathlib import Path

from flashgames.core.models import WineArch

__all__ = ["WineMissing", "wine_binary", "wine_env", "winetricks_binary"]


class WineMissing(RuntimeError):
    """Wine is not installed. The caller turns this into a plain-English message."""


def wine_binary() -> str:
    """The Wine executable to use, preferring the plain ``wine`` wrapper.

    ``wine`` dispatches to the right bitness for the prefix; calling ``wine64``
    directly against a win32 prefix is a classic way to get a confusing failure.
    """
    from flashgames.core.runner import which

    for candidate in ("wine", "wine-stable", "wine-development"):
        found = which(candidate)
        if found:
            return found
    msg = "wine is not installed"
    raise WineMissing(msg)


def winetricks_binary() -> str:
    from flashgames.core.runner import which

    found = which("winetricks")
    if found is None:
        msg = "winetricks is not installed"
        raise WineMissing(msg)
    return found


def wine_env(
    prefix: Path,
    *,
    arch: WineArch = WineArch.WIN32,
    debug: bool = False,
    overrides: dict[str, str] | None = None,
    extra: dict[str, str] | None = None,
) -> dict[str, str]:
    """Build the environment for a Wine command against ``prefix``.

    Inherits the caller's environment because Wine needs ``DISPLAY`` /
    ``WAYLAND_DISPLAY``, ``XDG_RUNTIME_DIR`` and the user's locale to start at all,
    then pins the FlashGames-specific variables on top.

    ``WINEARCH`` is only meaningful when the prefix is first created and is fixed
    from then on, but passing it consistently is harmless and makes the intent
    visible in the logs.
    """
    env = dict(os.environ)
    env["WINEPREFIX"] = str(prefix)
    env["WINEARCH"] = str(arch.value)
    # Quiet by default: a 2004 game generates a torrent of fixme noise that slows
    # the whole thing down on a 2012 laptop. Expert logging turns it back on.
    env["WINEDEBUG"] = "fixme-all" if debug else "-all"
    # Never let Wine pop its own "install mono/gecko?" dialogs mid-install; the app
    # decides what to install and says so in its own words.
    env["WINEDLLOVERRIDES"] = _overrides_string(overrides)
    env.setdefault("DISPLAY", os.environ.get("DISPLAY", ":0"))
    if extra:
        env.update(extra)
    return env


def _overrides_string(overrides: dict[str, str] | None) -> str:
    """Serialise DLL overrides, always disabling the Mono and Gecko prompts."""
    merged = {"mscoree": "", "mshtml": ""}
    if overrides:
        merged.update(overrides)
    return ";".join(f"{dll}={mode}" for dll, mode in sorted(merged.items()))
