"""The plain disc check — no protection product, just "is the CD in the drive?".

This is the good news case, and it is the one FlashGames is genuinely best at:
Wine handles a volume-label check fine *provided* the disc is mapped into the
prefix as a real CD-ROM device, which is what ``prefix/dosdevices.py`` does.

It is detected by *absence*: an autorun target, no protection artefacts anywhere,
and an executable that mentions the volume label. Because it is an absence test it
runs after every other detector, in :func:`flashgames.disc.drm.detect_all`.
"""

from __future__ import annotations

from flashgames.core.models import DiscScan, Finding
from flashgames.disc.drm.base import Weight, combine

__all__ = ["SCHEME", "detect_plain_disc_check"]

SCHEME = "disc_check"

DISPLAY_NAME = "simple disc check"

EXPLANATION = (
    "This disc has no copy-protection software on it — it just wants to see the CD "
    "in the drive while you play. FlashGames maps your drive into the game so that "
    "works exactly as it did on Windows."
)


def detect_plain_disc_check(scan: DiscScan) -> Finding | None:
    """Confidence that this disc only performs an ordinary volume-label check."""
    weights: list[float] = []
    evidence: list[str] = []

    if scan.autorun_target:
        weights.append(0.4)
        evidence.append(f"autorun.inf runs {scan.autorun_target}")

    if scan.installers:
        weights.append(0.3)
        evidence.append(f"installer {scan.installers[0]}")

    label = (scan.volume_label or "").strip().lower()
    if label:
        for info in scan.pe:
            if f"label:{label}" in info.signatures:
                weights.append(Weight.SIGNATURE)
                evidence.append(f"{info.path} contains the volume label {label!r}")
                break

    if not weights:
        return None
    return Finding(scheme=SCHEME, confidence=combine(weights), evidence=tuple(evidence))
