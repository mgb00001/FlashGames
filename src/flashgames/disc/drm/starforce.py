"""StarForce (Protection Technology).

Ring-0 by design: the protection installs its own kernel drivers and talks to the
ATAPI layer directly. There is no Wine path at all.
"""

from __future__ import annotations

from flashgames.disc.drm.base import Detector

__all__ = ["DETECTOR"]

DETECTOR = Detector(
    scheme="starforce",
    display_name="StarForce",
    artefacts=(
        "protect.dll",
        "protect.exe",
        "prostart.exe",
        "sfdrv01.sys",
        "sfhlp01.sys",
        "sfhlp02.sys",
        "sfsync02.sys",
        "sfsync03.sys",
        "sfvfs02.sys",
        "psagcd.dll",
        "tpkd.sys",
    ),
    signatures={
        "starforce-name": b"StarForce",
        "starforce-protech": b"Protection Technology",
    },
    needs_kernel_driver=True,
    explanation=(
        "This disc uses StarForce copy protection. StarForce installs its own "
        "Windows drivers and talks to the disc drive at a level Wine has no way to "
        "reach, so it cannot work here at all. A Windows XP virtual machine is the "
        "only route — and check for a publisher patch first, because several "
        "StarForce titles were re-released without it."
    ),
    docs_url="https://wiki.winehq.org/Copy_Protection",
)
