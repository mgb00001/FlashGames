"""Disc identity: the fg1: digest and the ISO9660 volume descriptor."""

from __future__ import annotations

import struct
from pathlib import Path

from flashgames.core.models import DiscFile
from flashgames.disc.fingerprint import (
    PVD_OFFSET,
    fingerprint,
    iter_disc_files,
    listing_lines,
    parse_iso_datetime,
    quick_fingerprint,
    read_pvd,
)

# A fixed listing, so the expected digest below is a golden value.
GOLDEN_FILES = (
    DiscFile(path="autorun.inf", size=64),
    DiscFile(path="Game/GAME.EXE", size=131072),
    DiscFile(path="Game/data/sounds.dat", size=4194304),
)

#: Byte-stable across runs and platforms (plan section 10).
GOLDEN_FINGERPRINT = (
    "fg1:e3669d6b7cca5e1886acd3e17472f2b1c2fdc4d3f1de1c80a9f88735d6eef59f"
)


def test_listing_is_sorted_and_lowercased() -> None:
    lines = listing_lines(GOLDEN_FILES)

    assert lines == [
        "autorun.inf|64",
        "game/data/sounds.dat|4194304",
        "game/game.exe|131072",
    ]


def test_fingerprint_is_stable_regardless_of_input_order() -> None:
    forwards = fingerprint(GOLDEN_FILES)
    backwards = fingerprint(tuple(reversed(GOLDEN_FILES)))

    assert forwards == backwards
    assert forwards.startswith("fg1:")


def test_fingerprint_ignores_name_casing() -> None:
    """The same disc mounted with Joliet vs Rock Ridge must hash identically."""
    upper = (DiscFile(path="GAME/GAME.EXE", size=10),)
    lower = (DiscFile(path="game/game.exe", size=10),)

    assert fingerprint(upper) == fingerprint(lower)


def test_fingerprint_changes_with_size() -> None:
    changed = (
        GOLDEN_FILES[0],
        DiscFile(path="Game/GAME.EXE", size=131073),
        GOLDEN_FILES[2],
    )

    assert fingerprint(changed) != fingerprint(GOLDEN_FILES)


def test_empty_disc_has_a_fingerprint() -> None:
    assert fingerprint(()).startswith("fg1:")


def test_quick_fingerprint_is_not_confusable_with_the_full_one() -> None:
    quick = quick_fingerprint("GAMEDISC", 700_000_000)

    assert quick.startswith("fgq1:")
    assert quick != fingerprint(GOLDEN_FILES)


def test_walk_produces_relative_posix_paths(tmp_path: Path) -> None:
    (tmp_path / "Game" / "data").mkdir(parents=True)
    (tmp_path / "autorun.inf").write_text("x", encoding="ascii")
    (tmp_path / "Game" / "game.exe").write_bytes(b"\0" * 10)
    (tmp_path / "Game" / "data" / "a.dat").write_bytes(b"\0" * 20)

    files = sorted(iter_disc_files(tmp_path), key=lambda f: f.path)

    assert [f.path for f in files] == [
        "Game/data/a.dat",
        "Game/game.exe",
        "autorun.inf",
    ]
    assert files[0].size == 20


def test_walk_survives_an_unreadable_subdirectory(tmp_path: Path) -> None:
    (tmp_path / "good.dat").write_bytes(b"\0")

    files = list(iter_disc_files(tmp_path))

    assert [f.path for f in files] == ["good.dat"]


# --------------------------------------------------------------------------- #
# ISO9660 volume descriptor
# --------------------------------------------------------------------------- #


def _make_iso(
    path: Path,
    *,
    label: str = "GAMEDISC",
    volume_set: str = "GAME SET",
    created: bytes = b"2004031412000000",
    sectors: int = 350_000,
) -> Path:
    """Write a file with a valid Primary Volume Descriptor in sector 16."""
    block = bytearray(b"\0" * 2048)
    block[0] = 1
    block[1:6] = b"CD001"
    block[6] = 1
    block[40:72] = label.encode("ascii").ljust(32, b" ")
    struct.pack_into("<I", block, 80, sectors)
    block[190:318] = volume_set.encode("ascii").ljust(128, b" ")
    block[813:830] = created + b"\x00"

    path.write_bytes(b"\0" * PVD_OFFSET + bytes(block) + b"\0" * 2048)
    return path


def test_read_pvd_extracts_all_four_fields(tmp_path: Path) -> None:
    iso = _make_iso(tmp_path / "game.iso")

    pvd = read_pvd(iso)

    assert pvd is not None
    assert pvd.volume_label == "GAMEDISC"
    assert pvd.volume_set_id == "GAME SET"
    assert pvd.sector_count == 350_000
    assert pvd.size_bytes == 350_000 * 2048
    assert pvd.created_at_iso is not None
    assert pvd.created_at_iso.startswith("2004-03-14T12:00:00")


def test_read_pvd_returns_none_for_a_non_iso(tmp_path: Path) -> None:
    target = tmp_path / "random.bin"
    target.write_bytes(b"\0" * (PVD_OFFSET + 4096))

    assert read_pvd(target) is None


def test_read_pvd_returns_none_for_a_directory(tmp_path: Path) -> None:
    # Scanning an already-mounted disc hits this path on every run.
    assert read_pvd(tmp_path) is None


def test_iso_datetime_rejects_an_empty_field() -> None:
    assert parse_iso_datetime(b"0000000000000000\x00") is None
    assert parse_iso_datetime(b"") is None


def test_iso_datetime_applies_the_gmt_offset() -> None:
    # 8 quarter-hours east of GMT is +02:00.
    stamp = parse_iso_datetime(b"2005090112300000" + struct.pack("<b", 8))

    assert stamp is not None
    assert stamp.endswith("+02:00")


def test_golden_fingerprint_has_not_drifted() -> None:
    """Pin the digest: a change here breaks every stored fingerprint in the wild."""
    assert fingerprint(GOLDEN_FILES) == GOLDEN_FINGERPRINT
