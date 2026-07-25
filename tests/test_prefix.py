"""Wine prefixes: the Windows-version registry table and the dosdevices mapping.

Nothing here needs Wine. The registry commands are built as data and asserted as
data; the dosdevices mapping is symlinks in a ``tmp_path``. Tests that genuinely
need a Wine installation carry ``@pytest.mark.wine`` and are skipped in CI.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from flashgames.core.models import WindowsVersion, WineArch
from flashgames.prefix import dosdevices
from flashgames.prefix.env import wine_env
from flashgames.prefix.manager import destroy_prefix
from flashgames.prefix.tricks import InvalidVerb, validate_verb
from flashgames.prefix.winecfg import (
    WINDOWS_VERSIONS,
    parse_current_version,
    registry_commands,
)

# --------------------------------------------------------------------------- #
# The Windows version table
# --------------------------------------------------------------------------- #


def test_every_windows_version_has_a_spec() -> None:
    assert set(WINDOWS_VERSIONS) == set(WindowsVersion)


@pytest.mark.parametrize(
    ("version", "current", "build"),
    [
        (WindowsVersion.XP, "5.1", "2600"),
        (WindowsVersion.VISTA, "6.0", "6002"),
        (WindowsVersion.WIN7, "6.1", "7601"),
    ],
)
def test_the_documented_version_numbers_are_used(
    version: WindowsVersion, current: str, build: str
) -> None:
    """Plan section 5.1 pins these exact values; a typo here is a silent bug."""
    spec = WINDOWS_VERSIONS[version]

    assert spec.current_version == current
    assert spec.build_number == build


def test_registry_commands_set_all_four_values() -> None:
    commands = registry_commands(WindowsVersion.XP)
    values = {argv[argv.index("/v") + 1] for argv in commands}

    assert values == {
        "CurrentVersion",
        "CurrentBuildNumber",
        "CSDVersion",
        "ProductType",
    }
    # Every one is a non-interactive overwrite: no winecfg, no prompts.
    for argv in commands:
        assert argv[1:3] == ["reg", "add"]
        assert argv[-1] == "-f" or argv[-1] == "/f"


def test_xp_reports_service_pack_three() -> None:
    """Installers of this era commonly test for a service-pack floor."""
    commands = registry_commands(WindowsVersion.XP)
    csd = next(a for a in commands if "CSDVersion" in a)

    assert csd[csd.index("/d") + 1] == "Service Pack 3"


def test_no_registry_command_shells_out_to_winecfg() -> None:
    for version in WindowsVersion:
        for argv in registry_commands(version):
            assert "winecfg" not in " ".join(argv)


@pytest.mark.parametrize(
    ("output", "expected"),
    [
        ("    CurrentVersion    REG_SZ    5.1", WindowsVersion.XP),
        ("    CurrentVersion    REG_SZ    6.1", WindowsVersion.WIN7),
        ("    CurrentVersion    REG_SZ    99.9", None),
        ("nothing useful", None),
        ("", None),
    ],
)
def test_reading_the_version_back(output: str, expected: WindowsVersion | None) -> None:
    assert parse_current_version(output) is expected


# --------------------------------------------------------------------------- #
# The environment
# --------------------------------------------------------------------------- #


def test_wine_env_pins_the_prefix_and_silences_the_mono_prompt(tmp_path: Path) -> None:
    env = wine_env(tmp_path, arch=WineArch.WIN32)

    assert env["WINEPREFIX"] == str(tmp_path)
    assert env["WINEARCH"] == "win32"
    # An unattended install must never stop on Wine's own dialogs.
    assert "mscoree=" in env["WINEDLLOVERRIDES"]
    assert "mshtml=" in env["WINEDLLOVERRIDES"]


def test_wine_env_is_quiet_unless_debugging(tmp_path: Path) -> None:
    assert wine_env(tmp_path)["WINEDEBUG"] == "-all"
    assert wine_env(tmp_path, debug=True)["WINEDEBUG"] == "fixme-all"


# --------------------------------------------------------------------------- #
# dosdevices — the detail plan 5.1 says most guides get wrong
# --------------------------------------------------------------------------- #


def test_mapping_a_disc_creates_both_links(tmp_path: Path) -> None:
    mapping = dosdevices.map_disc(
        tmp_path, mount_point="/media/user/GAMEDISC", device="/dev/sr0"
    )

    letter = tmp_path / "dosdevices" / "d:"
    device = tmp_path / "dosdevices" / "d::"

    assert letter.is_symlink()
    assert device.is_symlink()
    assert letter.readlink() == Path("/media/user/GAMEDISC")
    # Without this second link Wine calls the drive a hard disk and label checks fail.
    assert device.readlink() == Path("/dev/sr0")
    assert mapping.is_cdrom


def test_mapping_without_a_device_is_not_a_cdrom(tmp_path: Path) -> None:
    mapping = dosdevices.map_disc(tmp_path, mount_point="/media/user/GAMEDISC")

    assert not mapping.is_cdrom
    assert not (tmp_path / "dosdevices" / "d::").exists()


def test_a_stale_device_link_is_cleared_rather_than_left_pointing_at_the_old_disc(
    tmp_path: Path,
) -> None:
    dosdevices.map_disc(tmp_path, mount_point="/media/user/DISC1", device="/dev/sr0")
    dosdevices.map_disc(tmp_path, mount_point="/media/user/DISC2")

    assert not (tmp_path / "dosdevices" / "d::").exists()


def test_remapping_replaces_the_previous_disc(tmp_path: Path) -> None:
    dosdevices.map_disc(tmp_path, mount_point="/media/user/DISC1", device="/dev/sr0")
    dosdevices.map_disc(tmp_path, mount_point="/media/user/DISC2", device="/dev/sr1")

    assert (tmp_path / "dosdevices" / "d:").readlink() == Path("/media/user/DISC2")
    assert (tmp_path / "dosdevices" / "d::").readlink() == Path("/dev/sr1")


def test_an_iso_maps_through_its_loop_device(tmp_path: Path) -> None:
    mapping = dosdevices.map_disc(
        tmp_path, mount_point="/media/user/GAMEDISC", device="/dev/loop7"
    )

    assert mapping.is_cdrom
    assert (tmp_path / "dosdevices" / "d::").readlink() == Path("/dev/loop7")


def test_unmapping_removes_both_links(tmp_path: Path) -> None:
    dosdevices.map_disc(tmp_path, mount_point="/media/user/GAMEDISC", device="/dev/sr0")

    dosdevices.unmap_disc(tmp_path)

    assert not (tmp_path / "dosdevices" / "d:").exists()
    assert not (tmp_path / "dosdevices" / "d::").exists()


def test_unmapping_something_absent_is_not_an_error(tmp_path: Path) -> None:
    dosdevices.unmap_disc(tmp_path)  # must not raise


@pytest.mark.parametrize("letter", ["c", "z", "C", "z:"])
def test_wine_reserved_letters_are_refused(tmp_path: Path, letter: str) -> None:
    with pytest.raises(ValueError, match="reserved"):
        dosdevices.map_disc(tmp_path, mount_point="/media/user/X", letter=letter)


@pytest.mark.parametrize("letter", ["", "dd", "1", "!"])
def test_nonsense_drive_letters_are_refused(tmp_path: Path, letter: str) -> None:
    with pytest.raises(ValueError):
        dosdevices.map_disc(tmp_path, mount_point="/media/user/X", letter=letter)


def test_listing_mappings_reports_both_halves(tmp_path: Path) -> None:
    dosdevices.map_disc(tmp_path, mount_point="/media/user/GAMEDISC", device="/dev/sr0")
    dosdevices.map_disc(
        tmp_path, mount_point="/media/user/OTHER", device="/dev/sr1", letter="e"
    )

    mappings = {m.letter: m for m in dosdevices.list_mappings(tmp_path)}

    assert mappings["d"].device == Path("/dev/sr0")
    assert mappings["e"].mount_point == Path("/media/user/OTHER")
    assert mappings["d"].drive == "D:"


def test_finding_a_free_letter_prefers_d_then_moves_on(tmp_path: Path) -> None:
    assert dosdevices.find_free_letter(tmp_path) == "d"

    dosdevices.map_disc(tmp_path, mount_point="/media/user/GAMEDISC", device="/dev/sr0")

    assert dosdevices.find_free_letter(tmp_path) == "e"


# --------------------------------------------------------------------------- #
# Destroying a prefix
# --------------------------------------------------------------------------- #


def test_destroying_something_outside_the_prefixes_directory_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A bug that passed the wrong path here would delete the user's data."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    victim = tmp_path / "important"
    victim.mkdir()

    with pytest.raises(ValueError, match="refusing to delete"):
        destroy_prefix(victim)

    assert victim.exists()


def test_destroying_the_prefixes_root_itself_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    from flashgames.core.paths import paths

    root = paths().prefixes
    root.mkdir(parents=True)

    with pytest.raises(ValueError, match="refusing"):
        destroy_prefix(root)

    assert root.exists()


def test_destroying_a_real_prefix_works(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    from flashgames.core.paths import paths

    target = paths().prefix_for("some-game")
    (target / "drive_c").mkdir(parents=True)

    assert destroy_prefix(target) is True
    assert not target.exists()
    # Second call is a no-op rather than an error.
    assert destroy_prefix(target) is False


# --------------------------------------------------------------------------- #
# winetricks verbs
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("verb", ["d3dx9", "vcrun2005", "corefonts", "dotnet20sp2"])
def test_real_verbs_are_accepted(verb: str) -> None:
    assert validate_verb(verb) == verb


@pytest.mark.parametrize(
    "verb",
    [
        "d3dx9; rm -rf /",
        "--force",
        "../../etc/passwd",
        "D3DX9",
        "",
        "annihilate",  # would delete the prefix behind our back
        "shell",
    ],
)
def test_verbs_that_are_not_verbs_are_refused(verb: str) -> None:
    with pytest.raises(InvalidVerb):
        validate_verb(verb)
