"""TAGES / SolidShield.

Uses a driver plus deliberately unreadable "twin sectors", and scatters decoy
files to confuse scanners. Common on European releases from about 2002 onward.
"""

from __future__ import annotations

from flashgames.disc.drm.base import Detector

__all__ = ["DETECTOR"]

DETECTOR = Detector(
    scheme="tages",
    display_name="TAGES",
    artefacts=(
        "tages.dll",
        "tagesclient.exe",
        "tagesclient.dll",
        "devious.dll",
        "devil.dll",
        "hurricane.dll",
        "atmclient.dll",
        "solidshield.dll",
    ),
    signatures={"tages-name": b"TAGES", "tages-solidshield": b"SolidShield"},
    needs_kernel_driver=True,
    explanation=(
        "This disc uses TAGES protection. TAGES needs a Windows driver and relies on "
        "sectors that are unreadable by design, neither of which Wine can provide. "
        "A Windows XP virtual machine with the original disc is the only reliable "
        "route."
    ),
    docs_url="https://wiki.winehq.org/Copy_Protection",
)
