"""Setting the Windows version without opening winecfg.

Plan section 5.1 is explicit: do not shell out to ``winecfg``, which is a GUI. Apply
the registry values directly, and keep the value table here as the single canonical
mapping.

The four values matter together. A game that checks ``GetVersionEx`` reads
``CurrentVersion`` and ``CurrentBuildNumber``; installers frequently also test
``CSDVersion`` for a service pack floor, and ``ProductType`` is what distinguishes
a workstation from a server — a few 2004-era installers refuse to run on "a server".
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from flashgames.core.models import WindowsVersion
from flashgames.core.runner import CommandResult, run
from flashgames.prefix.env import wine_binary, wine_env

__all__ = [
    "WINDOWS_VERSIONS",
    "WindowsVersionSpec",
    "apply_windows_version",
    "read_windows_version",
    "registry_commands",
]

_NT_CURRENT_VERSION = r"HKLM\Software\Microsoft\Windows NT\CurrentVersion"
_PRODUCT_OPTIONS = r"HKLM\System\CurrentControlSet\Control\ProductOptions"


@dataclass(frozen=True, slots=True)
class WindowsVersionSpec:
    """The registry values that together make Wine report one Windows release."""

    label: str
    current_version: str
    build_number: str
    csd_version: str
    product_type: str = "WinNT"


#: The canonical mapping. Values are the ones Windows itself reported.
WINDOWS_VERSIONS: Mapping[WindowsVersion, WindowsVersionSpec] = {
    WindowsVersion.XP: WindowsVersionSpec(
        label="Windows XP",
        current_version="5.1",
        build_number="2600",
        csd_version="Service Pack 3",
    ),
    WindowsVersion.VISTA: WindowsVersionSpec(
        label="Windows Vista",
        current_version="6.0",
        build_number="6002",
        csd_version="Service Pack 2",
    ),
    WindowsVersion.WIN7: WindowsVersionSpec(
        label="Windows 7",
        current_version="6.1",
        build_number="7601",
        csd_version="Service Pack 1",
    ),
}


def registry_commands(version: WindowsVersion) -> list[list[str]]:
    """The ``wine reg add`` argv lists that set ``version``.

    Returned rather than executed so the exact sequence is assertable in a test
    without a Wine installation present.
    """
    spec = WINDOWS_VERSIONS[version]
    wine = "wine"
    return [
        [wine, "reg", "add", _NT_CURRENT_VERSION, "/v", "CurrentVersion",
         "/t", "REG_SZ", "/d", spec.current_version, "/f"],
        [wine, "reg", "add", _NT_CURRENT_VERSION, "/v", "CurrentBuildNumber",
         "/t", "REG_SZ", "/d", spec.build_number, "/f"],
        [wine, "reg", "add", _NT_CURRENT_VERSION, "/v", "CSDVersion",
         "/t", "REG_SZ", "/d", spec.csd_version, "/f"],
        [wine, "reg", "add", _PRODUCT_OPTIONS, "/v", "ProductType",
         "/t", "REG_SZ", "/d", spec.product_type, "/f"],
    ]  # fmt: skip


def apply_windows_version(
    prefix: Path,
    version: WindowsVersion,
    *,
    env: Mapping[str, str] | None = None,
    timeout: float = 60.0,
) -> list[CommandResult]:
    """Write the registry values for ``version`` into ``prefix``."""
    binary = wine_binary()
    environment = dict(env) if env is not None else wine_env(prefix)
    results: list[CommandResult] = []
    for argv in registry_commands(version):
        results.append(run([binary, *argv[1:]], env=environment, timeout=timeout))
    return results


def read_windows_version(
    prefix: Path,
    *,
    env: Mapping[str, str] | None = None,
    timeout: float = 60.0,
) -> WindowsVersion | None:
    """Read back what the prefix now reports, or None if it cannot be determined.

    Plan section 5.1: if you use ``winetricks winxp`` instead, *still verify the
    registry afterwards*. This is that verification, and it is why applying the
    values is not assumed to have worked.
    """
    binary = wine_binary()
    environment = dict(env) if env is not None else wine_env(prefix)
    result = run(
        [binary, "reg", "query", _NT_CURRENT_VERSION, "/v", "CurrentVersion"],
        env=environment,
        timeout=timeout,
    )
    if not result.ok:
        return None
    return parse_current_version(result.output)


def parse_current_version(output: str) -> WindowsVersion | None:
    """Pull the ``CurrentVersion`` value out of ``wine reg query`` output."""
    for line in output.splitlines():
        fields = line.split()
        if len(fields) >= 3 and fields[0] == "CurrentVersion":
            value = fields[-1]
            for version, spec in WINDOWS_VERSIONS.items():
                if spec.current_version == value:
                    return version
    return None


def describe(version: WindowsVersion) -> str:
    """Plain-English name for the verdict card."""
    return WINDOWS_VERSIONS[version].label


def commands_for_display(version: WindowsVersion) -> Sequence[str]:
    """The commands as strings, for the Expert toggle."""
    return [" ".join(argv) for argv in registry_commands(version)]
