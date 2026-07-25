"""SafeCast / C-Dilla (Macrovision).

SafeDisc's activation-oriented sibling, shipped with productivity software and some
game installers. It is a licence check rather than a disc check, so the failure
mode is an activation dialog, not a "please insert disc" loop.
"""

from __future__ import annotations

from flashgames.disc.drm.base import Detector

__all__ = ["DETECTOR"]

DETECTOR = Detector(
    scheme="safecast",
    display_name="SafeCast",
    artefacts=(
        "ioslink.dll",
        "ioslink.vxd",
        "ioslink.sys",
        "cdilla16.dll",
        "cdilla32.dll",
        "cdilla05.dll",
        "cdantsrv.exe",
    ),
    signatures={"safecast-cdilla": b"C-Dilla", "safecast-name": b"SafeCast"},
    needs_kernel_driver=False,
    explanation=(
        "This disc uses SafeCast, a licence-activation system rather than a disc "
        "check. Under Wine it usually shows an activation prompt that can't be "
        "completed, because the activation servers are long gone. A publisher patch "
        "is the only clean fix."
    ),
    docs_url="https://wiki.winehq.org/Copy_Protection",
)
