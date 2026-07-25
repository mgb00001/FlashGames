"""Shared machinery for the copy-protection detectors.

A detector is *data*: the filenames, directories, PE section names and marker
strings a scheme leaves behind, plus how bad the news is if it's found. Only
SafeDisc needs extra logic, and it overrides one hook.

Confidence combines evidence probabilistically — each independent signal reduces
the chance that everything we saw is a coincidence:

    confidence = 1 - Π (1 - weight_i)

so two weak signals beat one, no single signal ever reaches certainty, and the
result stays monotone as detectors gain artefacts over time.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from math import prod

from flashgames.core.models import DiscScan, Finding

__all__ = ["Detector", "Weight", "combine"]


class Weight:
    """How much each kind of evidence is worth."""

    ARTEFACT = 0.45  # a protection-specific filename on the disc
    DIRECTORY = 0.55  # a protection-specific directory
    SECTION = 0.60  # a protection-specific PE section name
    IMPORT = 0.30  # an imported DLL associated with the scheme
    SIGNATURE = 0.65  # a marker string inside the executable
    STRUCTURE = 0.50  # structural tell, e.g. a stub beside a .icd


def combine(weights: list[float]) -> float:
    """Probabilistic OR of independent signals, capped just short of certainty."""
    if not weights:
        return 0.0
    return round(min(1.0 - prod(1.0 - w for w in weights), 0.99), 3)


@dataclass(frozen=True, slots=True)
class Detector:
    """One copy-protection scheme, described by what it leaves on the disc."""

    scheme: str
    display_name: str
    #: Artefact filenames, lowercase, matched against any basename on the disc.
    artefacts: tuple[str, ...] = ()
    #: Top-level directory names, lowercase.
    directories: tuple[str, ...] = ()
    #: PE section names found in any inspected executable.
    sections: tuple[str, ...] = ()
    #: Imported DLL names, lowercase.
    imports: tuple[str, ...] = ()
    #: Marker strings searched for inside executables: label -> bytes.
    signatures: dict[str, bytes] = field(default_factory=dict)
    #: True when the scheme relies on a Windows kernel driver, which Wine cannot
    #: provide — the difference between "needs a fix" and "cannot work".
    needs_kernel_driver: bool = False
    #: Plain-English explanation, shown verbatim in the Disc Doctor.
    explanation: str = ""
    #: Community documentation for the scheme (never a crack).
    docs_url: str | None = None

    def detect(self, scan: DiscScan) -> Finding | None:
        """Return a Finding when this scheme's evidence is present, else None."""
        weights: list[float] = []
        evidence: list[str] = []

        for name in self.artefacts:
            for path in scan.find(name):
                weights.append(Weight.ARTEFACT)
                evidence.append(f"file {path}")

        for name in self.directories:
            if scan.has_dir(name):
                weights.append(Weight.DIRECTORY)
                evidence.append(f"directory {name}/")

        wanted_sections = {s.lower() for s in self.sections}
        wanted_imports = {i.lower() for i in self.imports}
        for info in scan.pe:
            for section in info.sections:
                if section.lower() in wanted_sections:
                    weights.append(Weight.SECTION)
                    evidence.append(f"PE section {section} in {info.path}")
            for imported in info.imports:
                if imported.lower() in wanted_imports:
                    weights.append(Weight.IMPORT)
                    evidence.append(f"{info.path} imports {imported}")
            for label in info.signatures:
                if label in self.signatures:
                    weights.append(Weight.SIGNATURE)
                    evidence.append(f"marker {label!r} in {info.path}")

        weights, evidence = self.extra_evidence(scan, weights, evidence)

        if not weights:
            return None
        return Finding(
            scheme=self.scheme,
            confidence=combine(weights),
            evidence=tuple(dict.fromkeys(evidence)),
        )

    def extra_evidence(
        self, scan: DiscScan, weights: list[float], evidence: list[str]
    ) -> tuple[list[float], list[str]]:
        """Hook for structural tells that aren't a filename or a section name."""
        return weights, evidence
