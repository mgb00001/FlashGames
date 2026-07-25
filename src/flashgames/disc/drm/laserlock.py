"""LaserLock (MLS LaserLock International).

Leaves an obvious ``LASERLOK`` directory full of deliberately corrupt sectors, plus
the ``NOMOUSE.SP`` marker file. The corrupt sectors are the protection, so a ripped
ISO never satisfies it.
"""

from __future__ import annotations

from flashgames.disc.drm.base import Detector

__all__ = ["DETECTOR"]

DETECTOR = Detector(
    scheme="laserlock",
    display_name="LaserLock",
    artefacts=(
        "nomouse.sp",
        "nomouse.com",
        "laserlok.in",
        "laserlok.o10",
        "laserlok.011",
    ),
    directories=("laserlok", "laserlock"),
    signatures={"laserlock-name": b"LASERLOK"},
    needs_kernel_driver=False,
    explanation=(
        "This disc uses LaserLock. LaserLock hides its check in sectors that are "
        "damaged on purpose, so the disc has to be the original — a copy will never "
        "pass, and Wine can't fake the damage. If the publisher released a patch, "
        "that's the way through."
    ),
    docs_url="https://wiki.winehq.org/Copy_Protection",
)
