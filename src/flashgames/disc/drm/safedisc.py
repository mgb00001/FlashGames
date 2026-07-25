"""SafeDisc (Macrovision / C-Dilla).

The most common protection on 2000–2007 retail discs and the most hopeless under
Wine: it needs ``secdrv.sys``, a Windows kernel driver that Microsoft itself
removed in 2015. The giveaway structure is a small ``GAME.EXE`` loader stub beside
a ``GAME.ICD`` holding the real, encrypted executable.
"""

from __future__ import annotations

from dataclasses import dataclass

from flashgames.core.models import DiscScan
from flashgames.disc.drm.base import Detector, Weight

__all__ = ["DETECTOR", "SafeDiscDetector"]


@dataclass(frozen=True, slots=True)
class SafeDiscDetector(Detector):
    """Adds the stub-beside-.icd structural test to the shared detector."""

    def extra_evidence(
        self, scan: DiscScan, weights: list[float], evidence: list[str]
    ) -> tuple[list[float], list[str]]:
        for info in scan.pe:
            if info.is_small_stub:
                weights.append(Weight.STRUCTURE)
                evidence.append(
                    f"{info.path} is a {info.size // 1024} KB stub beside a .icd file"
                )
        # A .icd paired with a same-named .exe still points at SafeDisc even when
        # we never got to inspect the stub's headers.
        icds = _stems_with_suffix(scan, ".icd")
        exes = _stems_with_suffix(scan, ".exe")
        paired = sorted(set(icds) & set(exes))
        if paired and not any(info.is_small_stub for info in scan.pe):
            weights.append(Weight.STRUCTURE)
            evidence.append(f"encrypted executable {paired[0]}.icd beside its loader")
        return weights, evidence


def _stems_with_suffix(scan: DiscScan, suffix: str) -> list[str]:
    """Lowercase path stems (directory included) of every file with ``suffix``."""
    return [
        f.path.lower().removesuffix(suffix)
        for f in scan.files
        if f.path.lower().endswith(suffix)
    ]


DETECTOR = SafeDiscDetector(
    scheme="safedisc",
    display_name="SafeDisc",
    artefacts=(
        "00000001.tmp",
        "00000002.tmp",
        "clcd16.dll",
        "clcd32.dll",
        "clokspl.exe",
        "dplayerx.dll",
        "drvmgt.dll",
        "secdrv.sys",
        "mcp.dll",
    ),
    signatures={
        # The version stamp Macrovision embeds in every SafeDisc loader.
        "safedisc-bog": b"BoG_ *90.0&!!",
        "safedisc-stxt774": b"stxt774",
        "safedisc-stxt371": b"stxt371",
    },
    needs_kernel_driver=True,
    explanation=(
        "This disc uses SafeDisc copy protection. SafeDisc needs a Windows driver "
        "called secdrv.sys, which Microsoft removed from Windows in 2015 because it "
        "was a security hole — so it doesn't exist for Wine to copy. Your options: "
        "check whether the publisher released a patch that removes the disc check, "
        "or run this title in a Windows XP virtual machine."
    ),
    docs_url="https://wiki.winehq.org/Copy_Protection",
)
