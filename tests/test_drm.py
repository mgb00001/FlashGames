"""DRM detection and the Disc Doctor's verdict, against fake disc trees."""

from __future__ import annotations

from pathlib import Path

import pytest

from flashgames.core.models import ActionKind, Playability
from flashgames.disc import drm
from flashgames.disc.drm.base import combine
from flashgames.disc.scan import parse_autorun, scan_disc
from flashgames.disc.verdict import build_disc_report, load_rules
from flashgames.titledb.loader import TitleDatabase
from tests import discs

# --------------------------------------------------------------------------- #
# Confidence arithmetic
# --------------------------------------------------------------------------- #


def test_confidence_grows_with_independent_evidence() -> None:
    one = combine([0.45])
    two = combine([0.45, 0.45])
    three = combine([0.45, 0.45, 0.45])

    assert one < two < three
    assert three <= 0.99


def test_confidence_is_capped_below_certainty() -> None:
    assert combine([0.9] * 20) == 0.99


def test_no_evidence_is_zero_confidence() -> None:
    assert combine([]) == 0.0


# --------------------------------------------------------------------------- #
# Detection
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("builder", "expected_scheme"),
    [
        ("safedisc", "safedisc"),
        ("securom", "securom"),
        ("starforce", "starforce"),
        ("laserlock", "laserlock"),
        ("tages", "tages"),
        ("cdcops", "cdcops"),
    ],
)
def test_each_scheme_is_detected_confidently(
    tmp_path: Path, builder: str, expected_scheme: str
) -> None:
    root = discs.BUILDERS[builder](tmp_path / "disc")
    scan = scan_disc(root)

    findings = drm.detect_all(scan)

    assert findings, f"{builder} produced no findings"
    top = findings[0]
    assert top.scheme == expected_scheme
    assert top.confidence >= drm.PROTECTION_CONFIDENCE
    assert top.evidence


def test_safedisc_reports_the_stub_and_icd_structure(tmp_path: Path) -> None:
    root = discs.make_safedisc_disc(tmp_path / "disc")
    scan = scan_disc(root)

    finding = next(f for f in drm.detect_all(scan) if f.scheme == "safedisc")
    evidence = " ".join(finding.evidence).lower()

    assert "secdrv.sys" in evidence
    assert "stub" in evidence or ".icd" in evidence
    assert "marker" in evidence


def test_securom_reports_its_pe_sections(tmp_path: Path) -> None:
    root = discs.make_securom_disc(tmp_path / "disc")
    scan = scan_disc(root)

    finding = next(f for f in drm.detect_all(scan) if f.scheme == "securom")

    assert any(".cms_t" in line for line in finding.evidence)


def test_a_clean_disc_reports_only_a_plain_disc_check(tmp_path: Path) -> None:
    root = discs.make_plain_disc(tmp_path / "disc")
    scan = scan_disc(root, volume_label="GAMEDISC")

    findings = drm.detect_all(scan)

    assert [f.scheme for f in findings] == ["disc_check"]


def test_the_plain_check_finds_the_volume_label_in_the_executable(
    tmp_path: Path,
) -> None:
    root = discs.make_plain_disc(tmp_path / "disc")
    scan = scan_disc(root, volume_label="GAMEDISC")

    finding = drm.detect_all(scan)[0]

    assert any("volume label" in line for line in finding.evidence)


def test_an_unrecognisable_disc_produces_no_findings(tmp_path: Path) -> None:
    root = discs.make_empty_disc(tmp_path / "disc")
    scan = scan_disc(root)

    assert drm.detect_all(scan) == ()


def test_the_plain_check_is_suppressed_when_protection_is_present(
    tmp_path: Path,
) -> None:
    """An absence test must not fire alongside a positive detection."""
    root = discs.make_safedisc_disc(tmp_path / "disc")
    scan = scan_disc(root)

    schemes = {f.scheme for f in drm.detect_all(scan)}

    assert "safedisc" in schemes
    assert "disc_check" not in schemes


def test_every_detector_is_registered_with_a_display_name_and_explanation() -> None:
    for detector in drm.DETECTORS:
        assert drm.display_name(detector.scheme) == detector.display_name
        assert drm.explanation(detector.scheme)
        # No detector may ship without telling the user what it means.
        assert len(detector.explanation) > 80


def test_kernel_driver_schemes_are_flagged() -> None:
    assert drm.needs_kernel_driver("safedisc")
    assert drm.needs_kernel_driver("starforce")
    assert drm.needs_kernel_driver("tages")
    assert not drm.needs_kernel_driver("cdcops")
    assert not drm.needs_kernel_driver("nonexistent")


def test_signature_table_is_the_union_of_every_detector() -> None:
    for detector in drm.DETECTORS:
        for label in detector.signatures:
            assert label in drm.ALL_SIGNATURES


# --------------------------------------------------------------------------- #
# Scanning
# --------------------------------------------------------------------------- #


def test_autorun_parsing_handles_the_usual_mess() -> None:
    values = parse_autorun(
        "[AutoRun]\r\nOPEN=.\\Game\\game.exe -window\r\nicon=game.ico,0\r\n"
    )

    assert values["open"] == ".\\Game\\game.exe -window"
    assert values["icon"] == "game.ico,0"


def test_autorun_parsing_falls_back_when_the_ini_is_broken() -> None:
    # No section header at all — configparser refuses, the line scan copes.
    values = parse_autorun("open=setup.exe\n")

    assert values["open"] == "setup.exe"


def test_autorun_target_is_resolved_to_a_real_path(tmp_path: Path) -> None:
    root = discs.make_plain_disc(tmp_path / "disc")
    (root / "autorun.inf").write_text(
        "[autorun]\nopen=.\\GAME\\GAME.EXE -nointro\n", encoding="ascii"
    )

    scan = scan_disc(root)

    # Written as GAME\GAME.EXE, present on disc as Game/game.exe.
    assert scan.autorun_target == "Game/game.exe"


def test_scan_collects_installers_and_executables(tmp_path: Path) -> None:
    root = discs.make_plain_disc(tmp_path / "disc")
    scan = scan_disc(root)

    assert "Setup.exe" in scan.installers
    assert "Game/game.exe" in scan.candidate_exes
    assert scan.file_count > 0
    assert scan.total_bytes > 0
    assert scan.fingerprint.startswith("fg1:")


def test_scan_limits_how_many_executables_it_reads(tmp_path: Path) -> None:
    from flashgames.disc.scan import MAX_PE_READS
    from tests.conftest import write_pe

    root = discs.make_plain_disc(tmp_path / "disc")
    for index in range(20):
        write_pe(root / f"extra{index}.exe")

    scan = scan_disc(root)

    assert len(scan.pe) <= MAX_PE_READS


def test_scan_uses_the_mount_point_name_as_the_label(tmp_path: Path) -> None:
    root = discs.make_plain_disc(tmp_path / "GAMEDISC")

    scan = scan_disc(root)

    assert scan.volume_label == "GAMEDISC"


def test_deep_probe_is_not_run_without_a_device(tmp_path: Path) -> None:
    root = discs.make_plain_disc(tmp_path / "disc")

    scan = scan_disc(root, deep=True)

    assert not scan.deep_probe_ran
    assert scan.unreadable_regions == 0


# --------------------------------------------------------------------------- #
# Verdicts
# --------------------------------------------------------------------------- #


def test_clean_disc_is_green(tmp_path: Path) -> None:
    root = discs.make_plain_disc(tmp_path / "disc")
    report = build_disc_report(scan_disc(root, volume_label="GAMEDISC"))

    assert report.playability is Playability.GREEN
    assert "in the drive" in report.explanation
    assert report.drm_scheme == "disc_check"


def test_safedisc_is_red_and_says_why(tmp_path: Path) -> None:
    root = discs.make_safedisc_disc(tmp_path / "disc")
    report = build_disc_report(scan_disc(root))

    assert report.playability is Playability.RED
    assert "secdrv.sys" in report.explanation
    assert "virtual machine" in report.explanation
    # The user must be offered the XP-VM route rather than left stuck.
    assert ActionKind.SUGGEST_XP_VM in {a.kind for a in report.actions}


def test_starforce_is_red(tmp_path: Path) -> None:
    root = discs.make_starforce_disc(tmp_path / "disc")

    assert build_disc_report(scan_disc(root)).playability is Playability.RED


def test_cdcops_is_amber_because_it_stays_in_user_space(tmp_path: Path) -> None:
    root = discs.make_cdcops_disc(tmp_path / "disc")

    assert build_disc_report(scan_disc(root)).playability is Playability.AMBER


def test_unrecognisable_disc_is_unknown_not_a_failure(tmp_path: Path) -> None:
    root = discs.make_empty_disc(tmp_path / "disc")
    report = build_disc_report(scan_disc(root))

    assert report.playability is Playability.UNKNOWN
    assert "Worth a try" in report.explanation


def test_an_official_patch_turns_red_into_amber(tmp_path: Path) -> None:
    database = TitleDatabase.from_payload(
        {
            "schema": 1,
            "titles": [
                {
                    "id": "patched-game",
                    "name": "Patched Game",
                    "match": {"volume_labels": ["GAMEDISC"]},
                    "drm": {"scheme": "safedisc", "confirmed": True},
                    "patches": [
                        {
                            "label": "Publisher 1.2 patch (removes the disc check)",
                            "url": "https://example.invalid/patch.exe",
                            "sha256": "a" * 64,
                            "patch_source": "official",
                        }
                    ],
                }
            ],
        }
    )
    root = discs.make_safedisc_disc(tmp_path / "disc")
    scan = scan_disc(root, volume_label="GAMEDISC")

    report = build_disc_report(scan, database=database)

    assert report.playability is Playability.AMBER
    assert report.title_id == "patched-game"
    assert ActionKind.DOWNLOAD_PATCH in {a.kind for a in report.actions}
    assert "official patch" in report.explanation


def test_a_gold_rated_title_overrides_the_scheme_mapping(tmp_path: Path) -> None:
    database = TitleDatabase.from_payload(
        {
            "schema": 1,
            "titles": [
                {
                    "id": "known-good",
                    "name": "Known Good",
                    "match": {"volume_labels": ["GAMEDISC"]},
                    "drm": {"scheme": "safedisc"},
                    "wine": {"verdict": "gold", "winetricks": ["d3dx9"]},
                }
            ],
        }
    )
    root = discs.make_safedisc_disc(tmp_path / "disc")

    report = build_disc_report(
        scan_disc(root, volume_label="GAMEDISC"), database=database
    )

    assert report.playability is Playability.GREEN
    assert report.winetricks == ("d3dx9",)


def test_rules_are_data_and_can_be_retuned(tmp_path: Path) -> None:
    override = tmp_path / "rules.toml"
    override.write_text(
        '[confidence]\nprotection = 0.5\n[schemes]\nsafedisc = "amber"\n',
        encoding="utf-8",
    )
    rules = load_rules(override)
    root = discs.make_safedisc_disc(tmp_path / "disc")

    report = build_disc_report(scan_disc(root), rules=rules)

    assert report.playability is Playability.AMBER


def test_an_invalid_rules_file_falls_back_to_the_bundled_one(tmp_path: Path) -> None:
    broken = tmp_path / "rules.toml"
    broken.write_text("this is not toml = = =", encoding="utf-8")

    rules = load_rules(broken)

    assert rules.schemes["safedisc"] == "red"


def test_physical_protection_is_reported_honestly(tmp_path: Path) -> None:
    from dataclasses import replace

    root = discs.make_plain_disc(tmp_path / "disc")
    scan = replace(
        scan_disc(root, volume_label="GAMEDISC"),
        deep_probe_ran=True,
        unreadable_regions=9,
    )

    report = build_disc_report(scan)

    assert report.playability is Playability.AMBER
    assert "damaged sectors" in report.explanation
    assert "may still ask for the original" in report.explanation


def test_report_serialises_to_json(tmp_path: Path) -> None:
    import json

    root = discs.make_safedisc_disc(tmp_path / "disc")
    payload = json.loads(build_disc_report(scan_disc(root)).to_json())

    assert payload["playability"] == "red"
    assert payload["findings"][0]["scheme"] == "safedisc"
    assert payload["scan"]["fingerprint"].startswith("fg1:")
