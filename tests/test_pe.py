"""The self-contained PE reader."""

from __future__ import annotations

from pathlib import Path

from flashgames.disc.pe import read_pe, scan_signatures
from tests.conftest import write_pe


def test_reads_sections_and_imports(tmp_path: Path) -> None:
    target = write_pe(
        tmp_path / "game.exe",
        sections=(".text", ".rdata", ".data"),
        imports=("kernel32.dll", "USER32.dll", "ddraw.dll"),
    )

    info = read_pe(target)

    assert info.is_pe
    assert info.machine == "i386"
    # .idata is appended by the builder to hold the import table.
    assert info.sections == (".text", ".rdata", ".data", ".idata")
    assert info.imports == ("kernel32.dll", "user32.dll", "ddraw.dll")
    assert info.error is None


def test_entry_point_section_is_identified(tmp_path: Path) -> None:
    target = write_pe(
        tmp_path / "packed.exe", sections=(".text", ".cms_t"), entry_in=".cms_t"
    )

    assert read_pe(target).entry_section == ".cms_t"


def test_pe32_plus_is_parsed(tmp_path: Path) -> None:
    target = write_pe(tmp_path / "game64.exe", machine=0x8664, plus=True)

    info = read_pe(target)

    assert info.is_pe
    assert info.machine == "amd64"
    assert "kernel32.dll" in info.imports


def test_non_pe_file_reports_cleanly(tmp_path: Path) -> None:
    target = tmp_path / "notes.txt"
    target.write_text("just text", encoding="ascii")

    info = read_pe(target)

    assert not info.is_pe
    assert info.error is not None
    assert info.sections == ()


def test_dos_binary_without_pe_header(tmp_path: Path) -> None:
    target = tmp_path / "old.exe"
    target.write_bytes(b"MZ" + b"\0" * 200)

    info = read_pe(target)

    assert not info.is_pe
    assert info.error is not None
    assert "PE signature" in info.error


def test_missing_file_does_not_raise(tmp_path: Path) -> None:
    info = read_pe(tmp_path / "absent.exe")

    assert not info.is_pe
    assert info.error is not None


def test_sibling_icd_is_detected(tmp_path: Path) -> None:
    write_pe(tmp_path / "GAME.EXE")
    (tmp_path / "GAME.ICD").write_bytes(b"\0" * 1024)
    siblings = frozenset(p.name.lower() for p in tmp_path.iterdir())

    info = read_pe(tmp_path / "GAME.EXE", siblings=siblings)

    assert info.has_sibling_icd
    assert info.is_small_stub


def test_large_stub_is_not_treated_as_a_loader(tmp_path: Path) -> None:
    write_pe(tmp_path / "BIG.EXE", payload=b"\0" * 3_000_000)
    (tmp_path / "BIG.ICD").write_bytes(b"\0" * 16)
    siblings = frozenset(p.name.lower() for p in tmp_path.iterdir())

    info = read_pe(tmp_path / "BIG.EXE", siblings=siblings)

    assert info.has_sibling_icd
    assert not info.is_small_stub


def test_signatures_are_found_in_section_data(tmp_path: Path) -> None:
    target = write_pe(tmp_path / "stub.exe", payload=b"BoG_ *90.0&!!  Yy>")

    info = read_pe(
        target, signatures={"safedisc-bog": b"BoG_ *90.0&!!", "absent": b"nothing here"}
    )

    assert info.signatures == ("safedisc-bog",)


def test_signature_scan_handles_large_files(tmp_path: Path) -> None:
    # Bigger than the full-scan limit, so the head+tail sampling path runs.
    target = tmp_path / "big.bin"
    target.write_bytes(b"\0" * (17 * 1024 * 1024) + b"TAIL-MARKER")

    assert scan_signatures(target, {"tail": b"TAIL-MARKER"}) == ("tail",)


def test_overlay_size_counts_data_past_the_last_section(tmp_path: Path) -> None:
    target = write_pe(tmp_path / "with-overlay.exe")
    with target.open("ab") as handle:
        handle.write(b"X" * 4096)

    assert read_pe(target).overlay_size == 4096
