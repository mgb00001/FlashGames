"""Distribution, kernel and session type.

Two checks come out of here: whether we are on a supported Ubuntu/Debian family
(anything else is a warning, a non-Linux kernel is a blocker) and whether the
session is Wayland or X11, which changes how old games get their fullscreen.
"""

from __future__ import annotations

from typing import Any

from flashgames.core.models import CheckResult, Status
from flashgames.probe.host import Host

__all__ = ["check_os", "check_session", "parse_os_release", "ubuntu_codename"]

SUPPORTED_UBUNTU = ("22.04", "24.04", "24.10", "25.04")
DEBIAN_FAMILY = ("ubuntu", "debian", "linuxmint", "pop", "elementary", "zorin")


def parse_os_release(text: str) -> dict[str, str]:
    """Parse ``/etc/os-release`` key=value lines, stripping quotes."""
    values: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def ubuntu_codename(os_release: dict[str, str]) -> str | None:
    """The apt codename to build a WineHQ sources entry from.

    Derived, never hardcoded: derivatives such as Mint set ``UBUNTU_CODENAME``
    alongside their own ``VERSION_CODENAME``, and the Ubuntu one is what WineHQ
    publishes against.
    """
    for key in ("UBUNTU_CODENAME", "DEBIAN_CODENAME", "VERSION_CODENAME"):
        value = os_release.get(key, "").strip()
        if value:
            return value
    return None


def check_os(host: Host) -> CheckResult:
    """Blocker off Linux; warning on an untested distribution."""
    os_release = parse_os_release(host.read_text("/etc/os-release") or "")
    kernel = host.run(["uname", "-r"])
    kernel_version = kernel.stdout.strip() if kernel.ok else ""

    distro_id = os_release.get("ID", "").lower()
    like = os_release.get("ID_LIKE", "").lower().split()
    version = os_release.get("VERSION_ID", "")
    pretty_name = os_release.get("PRETTY_NAME") or os_release.get("NAME") or ""
    codename = ubuntu_codename(os_release)

    raw: dict[str, Any] = {
        "id": distro_id,
        "id_like": like,
        "version_id": version,
        "pretty_name": pretty_name,
        "codename": codename,
        "kernel": kernel_version,
        "platform": host.system,
    }

    if host.system != "Linux":
        return CheckResult(
            key="os",
            label="Operating system",
            status=Status.FAIL,
            detail=f"{host.system or 'this system'} — FlashGames needs Linux",
            raw=raw,
            remediation=(
                "FlashGames sets up Wine on Ubuntu. On Windows your games already "
                "run natively; on macOS try Whisky or CrossOver instead."
            ),
            blocks_install=True,
        )

    if not distro_id:
        return CheckResult(
            key="os",
            label="Operating system",
            status=Status.UNKNOWN,
            detail=f"Unrecognised Linux (kernel {kernel_version or 'unknown'})",
            raw=raw,
            remediation="Setup may not be able to install Wine automatically here.",
        )

    detail = pretty_name or f"{distro_id} {version}".strip()

    if distro_id == "ubuntu" and version in SUPPORTED_UBUNTU:
        return CheckResult(
            key="os",
            label="Operating system",
            status=Status.PASS,
            detail=detail,
            raw=raw,
        )

    if distro_id in DEBIAN_FAMILY or any(f in like for f in DEBIAN_FAMILY):
        return CheckResult(
            key="os",
            label="Operating system",
            status=Status.WARN,
            detail=detail,
            raw=raw,
            remediation=(
                "FlashGames is tested on Ubuntu 22.04 and 24.04. Setup should still "
                "work here, but if installing Wine fails we'll fall back to the "
                "version in your own package manager."
            ),
        )

    return CheckResult(
        key="os",
        label="Operating system",
        status=Status.WARN,
        detail=detail,
        raw=raw,
        remediation=(
            "This isn't a Debian or Ubuntu system, so FlashGames can't install Wine "
            "for you. Install Wine yourself and the rest of the app will work."
        ),
    )


def check_session(host: Host) -> CheckResult:
    """Wayland is fine but needs a virtual desktop for old fullscreen games."""
    session = host.env("XDG_SESSION_TYPE").lower()
    desktop = host.env("XDG_CURRENT_DESKTOP")
    raw: dict[str, Any] = {"session_type": session, "desktop": desktop}

    if session == "wayland":
        return CheckResult(
            key="session",
            label="Display session",
            status=Status.PASS,
            detail="Wayland",
            raw=raw,
            remediation=(
                "Older games sometimes fight with Wayland over screen resolution. "
                "FlashGames gives pre-2006 titles their own window by default."
            ),
        )
    if session == "x11":
        return CheckResult(
            key="session",
            label="Display session",
            status=Status.PASS,
            detail="X11",
            raw=raw,
        )
    if not session:
        return CheckResult(
            key="session",
            label="Display session",
            status=Status.UNKNOWN,
            detail="No graphical session detected",
            raw=raw,
            remediation="Running headless is fine for `flashgames doctor`, "
            "but you'll need a desktop to play.",
        )
    return CheckResult(
        key="session",
        label="Display session",
        status=Status.WARN,
        detail=session,
        raw=raw,
        remediation="Untested session type; games may have trouble going fullscreen.",
    )
