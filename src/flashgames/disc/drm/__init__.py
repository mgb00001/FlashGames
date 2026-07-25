"""Copy-protection detectors.

FlashGames identifies protection schemes and explains them. It contains no code
that defeats one, and it never bundles or fetches a circumvention tool — see
"Legal and ethical guardrails" in the implementation plan.

Adding a scheme means adding one module here with a ``DETECTOR`` constant and
listing it in :data:`DETECTORS`. Nothing else changes.
"""

from __future__ import annotations

from flashgames.core.models import DiscScan, Finding
from flashgames.disc.drm import (
    cdcops,
    disccheck,
    laserlock,
    safecast,
    safedisc,
    securom,
    starforce,
    tages,
)
from flashgames.disc.drm.base import Detector

__all__ = [
    "ALL_SIGNATURES",
    "DETECTORS",
    "DETECTORS_BY_SCHEME",
    "PROTECTION_CONFIDENCE",
    "detect_all",
    "display_name",
    "explanation",
    "get_detector",
    "needs_kernel_driver",
]

#: Every protection detector, in the order the Disc Doctor reports them.
DETECTORS: tuple[Detector, ...] = (
    safedisc.DETECTOR,
    securom.DETECTOR,
    starforce.DETECTOR,
    laserlock.DETECTOR,
    tages.DETECTOR,
    cdcops.DETECTOR,
    safecast.DETECTOR,
)

DETECTORS_BY_SCHEME: dict[str, Detector] = {d.scheme: d for d in DETECTORS}

#: Confidence at or above which we treat a scheme as actually present.
PROTECTION_CONFIDENCE = 0.5

#: Union of every marker string, so an executable is read once for all detectors.
ALL_SIGNATURES: dict[str, bytes] = {
    label: needle for d in DETECTORS for label, needle in d.signatures.items()
}


def get_detector(scheme: str) -> Detector | None:
    return DETECTORS_BY_SCHEME.get(scheme)


def display_name(scheme: str | None) -> str:
    if scheme == disccheck.SCHEME:
        return disccheck.DISPLAY_NAME
    detector = DETECTORS_BY_SCHEME.get(scheme or "")
    return detector.display_name if detector else "unknown protection"


def explanation(scheme: str | None) -> str:
    if scheme == disccheck.SCHEME:
        return disccheck.EXPLANATION
    detector = DETECTORS_BY_SCHEME.get(scheme or "")
    return detector.explanation if detector else ""


def needs_kernel_driver(scheme: str | None) -> bool:
    detector = DETECTORS_BY_SCHEME.get(scheme or "")
    return bool(detector and detector.needs_kernel_driver)


def detect_all(scan: DiscScan) -> tuple[Finding, ...]:
    """Run every detector, most confident first.

    The plain disc-check detector is an absence test, so it only runs when no
    protection product was found with real confidence.
    """
    findings = [f for d in DETECTORS if (f := d.detect(scan)) is not None]
    protected = any(f.confidence >= PROTECTION_CONFIDENCE for f in findings)

    if not protected:
        plain = disccheck.detect_plain_disc_check(scan)
        if plain is not None:
            findings.append(plain)

    findings.sort(key=lambda f: (-f.confidence, f.scheme))
    return tuple(findings)
