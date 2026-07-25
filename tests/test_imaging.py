"""The Disc Vault: ddrescue progress parsing, burn gating, and loop bookkeeping.

Burning is manual QA (plan section 10) — it needs blank media and destroys it. What
is tested here is everything around it: the exact commands, the capability gate that
decides whether a Burn button appears at all, and the honesty of the result strings.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from flashgames.imaging.burn import (
    BurnCapability,
    blank_argv,
    burn_argv,
    drive_capability,
    make_iso_argv,
    parse_cdrom_info,
)
from flashgames.imaging.isomount import LoopRegistry, cleanup_orphans
from flashgames.imaging.rip import (
    PHYSICAL_PROTECTION_WARNING,
    RipResult,
    parse_progress,
    pass_one_argv,
    pass_two_argv,
    sha256_file,
)

# The reference machine's real /proc/sys/dev/cdrom/info, captured from the E6430.
E6430_CDROM_INFO = """CD-ROM information, Id: cdrom.c 3.20 2003/12/17

drive name:\t\tsr0
drive speed:\t\t24
drive # of slots:\t1
Can close tray:\t\t1
Can open tray:\t\t1
Can lock tray:\t\t1
Can change speed:\t1
Can select disk:\t0
Can read multisession:\t1
Can read MCN:\t\t1
Reports media changed:\t1
Can play audio:\t\t1
Can write CD-R:\t\t1
Can write CD-RW:\t1
Can read DVD:\t\t1
Can write DVD-R:\t1
Can write DVD-RAM:\t1
Can read MRW:\t\t0
Can write MRW:\t\t0
Can write RAM:\t\t1
"""

READ_ONLY_DRIVE = """CD-ROM information, Id: cdrom.c 3.20 2003/12/17

drive name:\t\tsr0
Can write CD-R:\t\t0
Can write CD-RW:\t0
Can read DVD:\t\t1
Can write DVD-R:\t0
Can write DVD-RAM:\t0
"""


# --------------------------------------------------------------------------- #
# ddrescue commands and progress
# --------------------------------------------------------------------------- #


def test_the_two_passes_are_the_documented_ones() -> None:
    """Plan section 6.1 specifies these flags exactly."""
    one = pass_one_argv("/dev/sr0", Path("/tmp/x.iso"), Path("/tmp/x.map"))
    two = pass_two_argv("/dev/sr0", Path("/tmp/x.iso"), Path("/tmp/x.map"))

    assert one[:5] == ["ddrescue", "-b", "2048", "-n", "-v"]
    assert two[:6] == ["ddrescue", "-b", "2048", "-d", "-r3", "-v"]
    # Both write the same map file: that is what makes the rip resumable.
    assert one[-1] == two[-1] == "/tmp/x.map"


def test_progress_is_parsed_from_a_real_status_line() -> None:
    line = "rescued: 612 MB, tried: 0 B, bad-sector: 0 B, bad areas: 0, run time: 1m 4s"

    progress = parse_progress(line)

    assert progress is not None
    assert progress.rescued_bytes == 612_000_000
    assert progress.bad_areas == 0


def test_progress_reports_damage() -> None:
    line = "rescued: 698 MB, pct rescued: 99.70%, bad-sector: 24576 B, bad areas: 3"

    progress = parse_progress(line)

    assert progress is not None
    assert progress.pct == pytest.approx(99.70)
    assert progress.bad_areas == 3
    assert progress.bad_bytes == 24576


def test_non_status_lines_are_ignored() -> None:
    assert parse_progress("GNU ddrescue 1.27") is None
    assert parse_progress("") is None


def test_a_perfect_rip_says_so() -> None:
    result = RipResult(
        ok=True,
        image=Path("/tmp/x.iso"),
        map_file=Path("/tmp/x.map"),
        pct_rescued=100.0,
    )

    assert result.perfect
    assert "100%" in result.describe()
    assert "perfect" in result.describe()


def test_a_partial_rip_is_honest_but_encouraging() -> None:
    """Plan section 6.1's exact framing: report the damage, don't write it off."""
    result = RipResult(
        ok=True,
        image=Path("/tmp/x.iso"),
        map_file=Path("/tmp/x.map"),
        pct_rescued=99.7,
        bad_areas=3,
        bad_bytes=12 * 2048,
    )

    described = result.describe()

    assert not result.perfect
    assert "99.7%" in described
    assert "12 unreadable sectors" in described
    assert "may still work" in described


def test_a_cancelled_rip_promises_it_can_resume() -> None:
    result = RipResult(
        ok=False, image=Path("/x.iso"), map_file=Path("/x.map"), cancelled=True
    )

    assert "pick up where you left off" in result.describe()


def test_the_physical_protection_warning_is_honest_about_what_a_copy_cannot_do() -> (
    None
):
    assert "may still ask for the original disc" in PHYSICAL_PROTECTION_WARNING


def test_sha256_of_a_file(tmp_path: Path) -> None:
    target = tmp_path / "image.iso"
    target.write_bytes(b"hello")

    assert sha256_file(target) == (
        "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824"
    )


# --------------------------------------------------------------------------- #
# The burn capability gate
# --------------------------------------------------------------------------- #


def test_the_reference_drive_reports_that_it_writes() -> None:
    """Captured from the real E6430: this unit is a writer, not read-only."""
    capability = parse_cdrom_info(E6430_CDROM_INFO)

    assert capability.drive == "sr0"
    assert capability.can_write_cd
    assert capability.can_write_dvd
    assert capability.can_read_dvd
    assert capability.can_burn
    assert "CDs and DVDs" in capability.describe()


def test_a_read_only_drive_hides_the_burner() -> None:
    capability = parse_cdrom_info(READ_ONLY_DRIVE)

    assert not capability.can_burn
    assert "not write them" in capability.describe()


def test_an_unreadable_info_file_means_no_burning() -> None:
    """Absent information must never be read as permission to burn."""
    capability = drive_capability("/nonexistent/cdrom/info")

    assert not capability.can_burn


def test_cd_and_dvd_use_different_tools() -> None:
    cd = burn_argv("/dev/sr0", Path("/tmp/x.iso"), is_dvd=False)
    dvd = burn_argv("/dev/sr0", Path("/tmp/x.iso"), is_dvd=True)

    assert cd[0] == "xorriso"
    assert "-sao" in cd
    assert dvd[0] == "growisofs"
    assert "/dev/sr0=/tmp/x.iso" in dvd


def test_media_type_is_chosen_by_size(tmp_path: Path) -> None:
    small = tmp_path / "cd.iso"
    small.write_bytes(b"0" * 1024)

    assert burn_argv("/dev/sr0", small)[0] == "xorriso"


def test_blanking_is_a_fast_blank() -> None:
    assert blank_argv("/dev/sr0") == ["wodim", "-v", "dev=/dev/sr0", "blank=fast"]


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("Jazz Jackrabbit 2", "JAZZ_JACKRABBIT_2"),
        ("bob's disc", "BOB_S_DISC"),
        ("", "FLASHGAMES"),
        ("x" * 50, "X" * 32),
    ],
)
def test_iso_labels_are_sanitised(label: str, expected: str) -> None:
    argv = make_iso_argv(Path("/src"), Path("/out.iso"), label=label)

    assert argv[argv.index("-V") + 1] == expected


def test_making_an_iso_keeps_long_filenames() -> None:
    """-J and -R preserve Joliet and Rock Ridge names; without them, 8.3 mangling."""
    argv = make_iso_argv(Path("/src"), Path("/out.iso"))

    assert "-J" in argv
    assert "-R" in argv


def test_a_capability_with_nothing_set_refuses_everything() -> None:
    assert not BurnCapability().can_burn


# --------------------------------------------------------------------------- #
# Loop device bookkeeping
# --------------------------------------------------------------------------- #


def test_loop_devices_are_recorded_and_forgotten(tmp_path: Path) -> None:
    registry = LoopRegistry(tmp_path / "loops.json")

    registry.add(Path("/dev/loop7"), Path("/isos/game.iso"))
    assert registry.entries() == {"/dev/loop7": "/isos/game.iso"}

    registry.remove(Path("/dev/loop7"))
    assert registry.entries() == {}


def test_orphans_that_no_longer_exist_are_simply_forgotten(tmp_path: Path) -> None:
    """A reboot removes the loop device; the registry must not trip over that."""
    registry = LoopRegistry(tmp_path / "loops.json")
    registry.add(Path("/dev/loop999"), Path("/isos/game.iso"))

    cleaned = cleanup_orphans(registry)

    assert cleaned == []
    assert registry.entries() == {}


def test_a_corrupt_registry_is_ignored_rather_than_fatal(tmp_path: Path) -> None:
    path = tmp_path / "loops.json"
    path.write_text("{not json", encoding="utf-8")

    assert LoopRegistry(path).entries() == {}
