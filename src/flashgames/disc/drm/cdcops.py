"""CD-Cops (Link Data Security).

An older, user-space scheme: the game executable is compressed into ``.GZ_`` /
``.W_X`` files and unpacked by ``CDCOPS.DLL`` after an angle-of-first-track check.
Because it stays in user space it occasionally works under Wine, so it is a
"needs a fix" rather than a flat no.
"""

from __future__ import annotations

from flashgames.disc.drm.base import Detector

__all__ = ["DETECTOR"]

DETECTOR = Detector(
    scheme="cdcops",
    display_name="CD-Cops",
    artefacts=("cdcops.dll", "cdcops.tmp", "cdcops32.dll"),
    signatures={"cdcops-name": b"CDcops", "cdcops-upper": b"CDCOPS"},
    needs_kernel_driver=False,
    explanation=(
        "This disc uses CD-Cops. It measures a physical property of the disc that a "
        "copy can't reproduce, but it runs as an ordinary program, so it sometimes "
        "works under Wine with the original disc in the drive. Worth trying."
    ),
    docs_url="https://wiki.winehq.org/Copy_Protection",
)
