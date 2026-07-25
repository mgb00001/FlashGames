"""Regression tests built from discs that have actually been in the drive.

Everything else in the suite runs against synthetic trees, which proves the logic
is self-consistent but cannot prove it matches reality. These tests are pinned to
captures from the real shelf, so a retuned confidence weight or a changed
fingerprint rule breaks a test instead of silently invalidating fingerprints that
have already been recorded in the wild.

Adding a disc: ``flashgames scan <mount> --device /dev/sr0 --json``, save the file
listing as ``<slug>.listing``, and add a case below with the values it reported.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

from flashgames.core.models import DiscFile, DiscScan, PeInfo, Playability
from flashgames.disc import drm
from flashgames.disc.fingerprint import fingerprint
from flashgames.disc.verdict import build_disc_report
from flashgames.titledb.loader import load_bundled

FIXTURES = Path(__file__).parent / "fixtures" / "discs"


def read_listing(name: str) -> tuple[DiscFile, ...]:
    """Load a captured ``path|size`` listing, ignoring the ``#`` header."""
    text = (FIXTURES / name).read_text(encoding="utf-8")
    files: list[DiscFile] = []
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        path, _, size = line.rpartition("|")
        files.append(DiscFile(path=path, size=int(size)))
    return tuple(files)


@dataclass(frozen=True)
class RealDisc:
    """A capture from the physical shelf."""

    slug: str
    listing: str
    volume_label: str
    fingerprint: str
    file_count: int
    total_bytes: int
    autorun_target: str
    expected_scheme: str
    expected_title_id: str
    expected_playability: Playability
    pe: tuple[PeInfo, ...]

    def to_scan(self) -> DiscScan:
        files = read_listing(self.listing)
        return DiscScan(
            root=f"/media/user/{self.volume_label}",
            fingerprint=fingerprint(files),
            volume_label=self.volume_label,
            file_count=len(files),
            total_bytes=sum(f.size for f in files),
            files=files,
            autorun_target=self.autorun_target,
            installers=(self.autorun_target,),
            candidate_exes=tuple(pe.path for pe in self.pe),
            pe=self.pe,
        )


# The Sims 2: University, disc 1 of 2. Pressed 2005-02-15, read on the reference
# E6430. The section names below are verbatim from the disc: 'stxt774' and
# 'stxt371' are SafeDisc's own sections, and the entry point living in 'stxt371'
# is the wrapper taking control before the game does.
SIMS2_UNIVERSITY = RealDisc(
    slug="the-sims-2-university",
    listing="sims2-university-disc1.listing",
    volume_label="Sims2EP1_1",
    fingerprint=(
        "fg1:2f20d369bc5e973ef9f91a9a6bb7b27ff255c22348e2388e459ffa22ac0d4503"
    ),
    file_count=1916,
    total_bytes=598345821,
    autorun_target="AutoRun.exe",
    expected_scheme="safedisc",
    expected_title_id="the-sims-2-university",
    expected_playability=Playability.RED,
    pe=(
        PeInfo(
            path="TSBin/Sims2EP1.exe",
            is_pe=True,
            machine="i386",
            sections=(
                ".text",
                ".rdata",
                ".data",
                "PIXO_RST",
                "PIXO_2D",
                "STLPORT_",
                "LBMPEG_D",
                ".rsrc",
                "stxt774",
                "stxt371",
            ),
            imports=("kernel32.dll", "advapi32.dll", "user32.dll", "d3d9.dll"),
            entry_section="stxt371",
            size=15757472,
            overlay_size=1351840,
            signatures=("safedisc-bog", "safedisc-stxt774", "safedisc-stxt371"),
        ),
    ),
)

REAL_DISCS = (SIMS2_UNIVERSITY,)
IDS = [disc.slug for disc in REAL_DISCS]


# --------------------------------------------------------------------------- #
# Fingerprint stability
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("disc", REAL_DISCS, ids=IDS)
def test_fingerprint_matches_the_real_disc(disc: RealDisc) -> None:
    """The digest recorded in titles.json is what this listing still produces.

    If this fails, ``fg1:`` has changed meaning and every fingerprint already in a
    title database — including the ones users have captured — is now wrong.
    """
    assert fingerprint(read_listing(disc.listing)) == disc.fingerprint


@pytest.mark.parametrize("disc", REAL_DISCS, ids=IDS)
def test_listing_totals_match_the_capture(disc: RealDisc) -> None:
    files = read_listing(disc.listing)
    assert len(files) == disc.file_count
    assert sum(f.size for f in files) == disc.total_bytes


# --------------------------------------------------------------------------- #
# Detection against real evidence
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("disc", REAL_DISCS, ids=IDS)
def test_real_disc_protection_is_detected(disc: RealDisc) -> None:
    findings = drm.detect_all(disc.to_scan())
    schemes = {f.scheme for f in findings}
    assert disc.expected_scheme in schemes, f"expected {disc.expected_scheme}"

    finding = next(f for f in findings if f.scheme == disc.expected_scheme)
    assert finding.confidence >= 0.9, (
        f"{disc.slug}: real disc scored only {finding.confidence:.0%}"
    )
    assert finding.evidence, "a finding with no evidence cannot be explained to a user"


@pytest.mark.parametrize("disc", REAL_DISCS, ids=IDS)
def test_real_disc_is_identified_and_judged(disc: RealDisc) -> None:
    """The bundled database recognises the disc, and the verdict is honest."""
    report = build_disc_report(disc.to_scan(), database=load_bundled())

    assert report.title_id == disc.expected_title_id
    assert report.playability is disc.expected_playability
    assert report.drm_scheme == disc.expected_scheme
    # Plain English, and specific enough to act on.
    assert "SafeDisc" in report.explanation
    assert report.actions, "a RED verdict must still offer the user somewhere to go"


@pytest.mark.parametrize("disc", REAL_DISCS, ids=IDS)
def test_real_disc_matches_by_fingerprint_alone(disc: RealDisc) -> None:
    """Identification must not depend on the volume label.

    A label is easy to fake and duplicated across regional pressings; the
    fingerprint is the primary key. Blanking the label must not lose the match.
    """
    scan = disc.to_scan()
    unlabelled = DiscScan(
        root=scan.root,
        fingerprint=scan.fingerprint,
        volume_label=None,
        file_count=scan.file_count,
        total_bytes=scan.total_bytes,
        files=scan.files,
        autorun_target=scan.autorun_target,
        candidate_exes=scan.candidate_exes,
        pe=scan.pe,
    )
    report = build_disc_report(unlabelled, database=load_bundled())
    assert report.title_id == disc.expected_title_id
