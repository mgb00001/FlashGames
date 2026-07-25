"""What compatibility tooling is already installed.

The point of this module is *reuse*: if someone already has Wine and Lutris, the
provisioning step should skip them rather than reinstall. It produces three
checks — Wine, the supporting tools, and 32-bit (i386) multiarch support.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from flashgames.core.models import CheckResult, Status
from flashgames.probe.host import Host

__all__ = [
    "MIN_WINE_VERSION",
    "SUPPORT_TOOLS",
    "ToolStatus",
    "check_i386",
    "check_support_tools",
    "check_wine",
    "find_tools",
    "parse_wine_version",
]

# Wine 9.0 is the first release with the DirectDraw/D3D work these titles want.
MIN_WINE_VERSION = (9, 0)

WINE_BINARIES = ("wine", "wine64", "wine-stable", "wine-development")

# name -> (apt package, what it's for, required?)
SUPPORT_TOOLS: dict[str, tuple[str, str, bool]] = {
    "winetricks": ("winetricks", "installs the runtimes games ask for", True),
    "ddrescue": ("gddrescue", "copies scratched discs", True),
    "xorriso": ("xorriso", "makes and burns disc images", True),
    "wodim": ("wodim", "blanks rewritable discs", False),
    "growisofs": ("dvd+rw-tools", "burns DVDs", False),
    "udisksctl": ("udisks2", "mounts discs without a password", True),
    "glxinfo": ("mesa-utils", "checks 3D support", False),
    "cabextract": ("cabextract", "unpacks Windows installers", False),
    "7z": ("p7zip-full", "unpacks archives", False),
    "lutris": ("lutris", "optional extra game manager", False),
    "bottles": ("bottles", "optional extra prefix manager", False),
}


@dataclass(frozen=True, slots=True)
class ToolStatus:
    name: str
    package: str
    purpose: str
    required: bool
    path: str | None

    @property
    def present(self) -> bool:
        return self.path is not None


def find_tools(host: Host) -> list[ToolStatus]:
    """Resolve every supporting tool on PATH."""
    return [
        ToolStatus(
            name=name,
            package=package,
            purpose=purpose,
            required=required,
            path=host.which(name),
        )
        for name, (package, purpose, required) in SUPPORT_TOOLS.items()
    ]


def parse_wine_version(text: str) -> tuple[int, int] | None:
    """``wine-9.0`` / ``wine-10.0-rc2`` / ``wine-8.0.2 (Staging)`` -> (9, 0)."""
    match = re.search(r"(\d+)\.(\d+)", text)
    if match is None:
        return None
    return int(match.group(1)), int(match.group(2))


def _flatpak_apps(host: Host) -> list[str]:
    result = host.run(["flatpak", "list", "--app", "--columns=application"])
    if not result.ok:
        return []
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def check_wine(host: Host) -> CheckResult:
    """Not a blocker: a missing Wine is exactly what setup exists to fix."""
    binary = next((name for name in WINE_BINARIES if host.which(name)), None)
    flatpaks = _flatpak_apps(host)
    wine_flatpak = [app for app in flatpaks if "wine" in app.lower()]

    raw: dict[str, Any] = {
        "binary": binary,
        "path": host.which(binary) if binary else None,
        "flatpak": wine_flatpak,
        "minimum_version": list(MIN_WINE_VERSION),
    }

    if binary is None:
        detail = "Not installed yet"
        if wine_flatpak:
            detail = (
                f"Not installed as a system package (found Flatpak {wine_flatpak[0]})"
            )
        return CheckResult(
            key="wine",
            label="Windows compatibility layer",
            status=Status.WARN,
            detail=detail,
            raw=raw,
            remediation="Choose 'Fix it for me' and FlashGames will install Wine.",
        )

    version_result = host.run([binary, "--version"])
    version_text = (
        version_result.output.strip().splitlines()[0] if version_result.ok else ""
    )
    version = parse_wine_version(version_text)
    raw["version_string"] = version_text
    raw["version"] = list(version) if version else None

    if version is None:
        return CheckResult(
            key="wine",
            label="Windows compatibility layer",
            status=Status.UNKNOWN,
            detail=f"{binary} is installed but didn't report a version",
            raw=raw,
        )

    pretty = f"Wine {version[0]}.{version[1]} installed"
    if version < MIN_WINE_VERSION:
        return CheckResult(
            key="wine",
            label="Windows compatibility layer",
            status=Status.WARN,
            detail=pretty,
            raw=raw,
            remediation=(
                f"Wine {MIN_WINE_VERSION[0]}.{MIN_WINE_VERSION[1]} or newer handles "
                "these older games much better. Setup can upgrade it for you."
            ),
        )

    return CheckResult(
        key="wine",
        label="Windows compatibility layer",
        status=Status.PASS,
        detail=pretty,
        raw=raw,
    )


def check_support_tools(host: Host) -> CheckResult:
    """One row covering winetricks, ddrescue, xorriso and friends."""
    tools = find_tools(host)
    missing_required = [t for t in tools if t.required and not t.present]
    missing_optional = [t for t in tools if not t.required and not t.present]
    present = [t for t in tools if t.present]

    raw: dict[str, Any] = {
        "present": [t.name for t in present],
        "missing_required": [t.name for t in missing_required],
        "missing_optional": [t.name for t in missing_optional],
        "packages_to_install": sorted({t.package for t in tools if not t.present}),
    }

    if missing_required:
        names = ", ".join(t.name for t in missing_required)
        return CheckResult(
            key="support_tools",
            label="Helper tools",
            status=Status.WARN,
            detail=f"{len(present)} of {len(tools)} installed — missing {names}",
            raw=raw,
            remediation="Setup installs these for you in one step.",
        )

    if missing_optional:
        return CheckResult(
            key="support_tools",
            label="Helper tools",
            status=Status.PASS,
            detail=f"All essential tools installed ({len(present)} of {len(tools)})",
            raw=raw,
        )

    return CheckResult(
        key="support_tools",
        label="Helper tools",
        status=Status.PASS,
        detail="Everything installed",
        raw=raw,
    )


def check_i386(host: Host) -> CheckResult:
    """32-bit multiarch. Without it, nearly every disc from this era won't install."""
    result = host.run(["dpkg", "--print-foreign-architectures"])
    architectures = result.stdout.split() if result.ok else []
    raw: dict[str, Any] = {
        "foreign_architectures": architectures,
        "dpkg_available": result.ok,
    }

    if not result.ok:
        return CheckResult(
            key="i386",
            label="32-bit support",
            status=Status.UNKNOWN,
            detail="Couldn't ask the package manager",
            raw=raw,
            remediation=(
                "On a non-Debian system, make sure your Wine install includes 32-bit "
                "support."
            ),
        )

    if "i386" in architectures:
        return CheckResult(
            key="i386",
            label="32-bit support",
            status=Status.PASS,
            detail="Enabled",
            raw=raw,
        )

    return CheckResult(
        key="i386",
        label="32-bit support",
        status=Status.WARN,
        detail="Not enabled yet",
        raw=raw,
        remediation=(
            "Games from this era are 32-bit programs. Setup switches this on — it's "
            "the first thing it does."
        ),
    )
