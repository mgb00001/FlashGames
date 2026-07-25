"""Graphics adapter, OpenGL level and (optionally) Vulkan.

OpenGL is what actually matters: the reference Intel HD 4000 reports GL 3.3, which
covers everything a 2004 Direct3D 8/9 title needs once Wine translates it. Vulkan
is a bonus that unlocks the DXVK path; its absence is never an error.
"""

from __future__ import annotations

import re
from typing import Any

from flashgames.core.models import MINIMUM, RECOMMENDED, CheckResult, Status
from flashgames.probe.host import Host

__all__ = ["check_gpu", "parse_glxinfo", "parse_lspci_vga", "parse_vulkan_summary"]

_GL_VERSION = re.compile(r"(\d+)\.(\d+)")


def parse_lspci_vga(text: str) -> list[str]:
    """Names of display controllers from ``lspci -nn`` (PCI class 03xx)."""
    adapters: list[str] = []
    for line in text.splitlines():
        if not re.search(r"\[03[0-9a-f]{2}\]", line, re.IGNORECASE):
            continue
        _, _, rest = line.partition(" ")
        # "VGA compatible controller [0300]: Intel ... [8086:0166] (rev 09)"
        _, _, name = rest.partition(":")
        adapters.append(name.strip() or rest.strip())
    return adapters


def parse_glxinfo(text: str) -> dict[str, str]:
    """Pull the interesting lines out of ``glxinfo -B``."""
    result: dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        for key, prefix in (
            ("vendor", "OpenGL vendor string:"),
            ("renderer", "OpenGL renderer string:"),
            ("version", "OpenGL version string:"),
            ("core_version", "OpenGL core profile version string:"),
            ("glsl", "OpenGL shading language version string:"),
            ("device", "Device:"),
        ):
            if stripped.startswith(prefix):
                result[key] = stripped[len(prefix) :].strip()
    return result


def _gl_tuple(version_string: str) -> tuple[int, int] | None:
    match = _GL_VERSION.search(version_string)
    if match is None:
        return None
    return int(match.group(1)), int(match.group(2))


def parse_vulkan_summary(text: str) -> list[str]:
    """Device names from ``vulkaninfo --summary``."""
    devices: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("deviceName"):
            _, _, name = stripped.partition("=")
            if name.strip():
                devices.append(name.strip())
    return devices


def check_gpu(host: Host) -> CheckResult:
    """Report the adapter and the best OpenGL version it advertises."""
    lspci = host.run(["lspci", "-nn"])
    adapters = parse_lspci_vga(lspci.stdout) if lspci.ok else []

    glx = host.run(["glxinfo", "-B"], timeout=15.0)
    gl = parse_glxinfo(glx.stdout) if glx.ok else {}
    best_version = max(
        (
            v
            for v in (
                _gl_tuple(gl.get("core_version", "")),
                _gl_tuple(gl.get("version", "")),
            )
            if v
        ),
        default=None,
    )

    vulkan = host.run(["vulkaninfo", "--summary"], timeout=15.0)
    vulkan_devices = parse_vulkan_summary(vulkan.stdout) if vulkan.ok else []

    renderer = gl.get("renderer") or (adapters[0] if adapters else "Unknown graphics")
    raw: dict[str, Any] = {
        "adapters": adapters,
        "renderer": renderer,
        "opengl": gl,
        "opengl_version": list(best_version) if best_version else None,
        "vulkan_devices": vulkan_devices,
        "glxinfo_available": glx.ok,
    }

    if best_version is None:
        # No glxinfo means mesa-utils isn't installed yet — that is a provisioning
        # step, not a hardware problem, so don't scare anyone.
        return CheckResult(
            key="gpu",
            label="Graphics",
            status=Status.UNKNOWN,
            detail=f"{renderer} — 3D support not measured yet",
            raw=raw,
            remediation=(
                "Run the setup step and FlashGames will install the small tool it "
                "needs to test 3D support."
            ),
        )

    pretty = f"{renderer} — OpenGL {best_version[0]}.{best_version[1]}"
    if vulkan_devices:
        pretty += ", Vulkan available"

    if best_version < MINIMUM.opengl_version:
        return CheckResult(
            key="gpu",
            label="Graphics",
            status=Status.FAIL,
            detail=pretty,
            raw=raw,
            remediation=(
                "This machine's 3D support is below what these games need. A missing "
                "graphics driver is the usual cause — check Additional Drivers."
            ),
            blocks_install=True,
        )

    if best_version < RECOMMENDED.opengl_version:
        return CheckResult(
            key="gpu",
            label="Graphics",
            status=Status.WARN,
            detail=pretty,
            raw=raw,
            remediation=(
                "2D and early 3D games will be fine; later 3D titles may be slow."
            ),
        )

    return CheckResult(
        key="gpu", label="Graphics", status=Status.PASS, detail=pretty, raw=raw
    )
