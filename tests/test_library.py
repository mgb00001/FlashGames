"""The catalogue, the generated launchers, and disc-insert debouncing."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from flashgames.core.db import open_library
from flashgames.core.models import (
    DiscReport,
    DiscScan,
    Finding,
    Playability,
    WindowsVersion,
    WineArch,
)
from flashgames.library.catalog import Catalog, GameRecord, slugify, summarise
from flashgames.library.launcher import (
    desktop_entry,
    launch_script,
    remove_launchers,
    write_launchers,
)
from flashgames.library.watcher import DEBOUNCE_SECONDS, Debouncer, DiscEvent


@pytest.fixture
def catalog() -> Catalog:
    return Catalog(open_library(":memory:"))


def make_report(
    *,
    fingerprint: str = "fg1:" + "a" * 64,
    label: str = "GAMEDISC",
    title_id: str | None = "example-game",
    title_name: str | None = "Example Game",
    playability: Playability = Playability.GREEN,
    scheme: str | None = None,
) -> DiscReport:
    findings = (Finding(scheme=scheme, confidence=0.9),) if scheme else ()
    return DiscReport(
        scan=DiscScan(
            root="/media/user/GAMEDISC",
            fingerprint=fingerprint,
            volume_label=label,
            file_count=3,
            total_bytes=1234,
        ),
        findings=findings,
        playability=playability,
        explanation="Looks fine.",
        title_id=title_id,
        title_name=title_name,
        windows_version=WindowsVersion.XP,
    )


# --------------------------------------------------------------------------- #
# Slugs
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("The Sims 2: University", "the-sims-2-university"),
        ("Jazz Jackrabbit 2", "jazz-jackrabbit-2"),
        ("  Spaces  Everywhere  ", "spaces-everywhere"),
        ("Bob's Quest!", "bob-s-quest"),
        ("???", "game"),
    ],
)
def test_slugify(name: str, expected: str) -> None:
    assert slugify(name) == expected


# --------------------------------------------------------------------------- #
# Catalogue
# --------------------------------------------------------------------------- #


def test_a_new_game_is_stored_and_read_back(catalog: Catalog) -> None:
    game = catalog.upsert_game(slug="example", title="Example Game")

    assert catalog.by_slug("example") == game
    assert game.play_count == 0
    assert game.created_at is not None


def test_upsert_does_not_wipe_fields_it_was_not_given(catalog: Catalog) -> None:
    """Re-scanning a disc must not forget where the game was installed."""
    catalog.upsert_game(
        slug="example",
        title="Example Game",
        install_dir_win=r"C:\Program Files\Example",
        exe_path_win=r"C:\Program Files\Example\game.exe",
    )

    catalog.upsert_game(slug="example", title="Example Game", volume_label="DISC1")

    game = catalog.by_slug("example")
    assert game is not None
    assert game.install_dir_win == r"C:\Program Files\Example"
    assert game.volume_label == "DISC1"


def test_registering_from_a_report_records_the_disc_and_its_findings(
    catalog: Catalog,
) -> None:
    report = make_report(scheme="safedisc", playability=Playability.RED)

    game = catalog.register_from_report(report)

    assert game.title == "Example Game"
    assert game.playability is Playability.RED
    assert game.drm_scheme == "safedisc"
    discs = catalog.discs_for(game.id)
    assert len(discs) == 1
    findings = catalog.conn.execute("SELECT * FROM findings").fetchall()
    assert [f["scheme"] for f in findings] == ["safedisc"]


def test_rescanning_the_same_disc_updates_rather_than_duplicates(
    catalog: Catalog,
) -> None:
    report = make_report(scheme="safedisc")

    catalog.register_from_report(report)
    catalog.register_from_report(report)

    assert len(catalog.conn.execute("SELECT * FROM discs").fetchall()) == 1
    # Findings are replaced, not appended, so confidence can be retuned safely.
    assert len(catalog.conn.execute("SELECT * FROM findings").fetchall()) == 1


def test_an_unidentified_disc_still_gets_a_shelf_entry(catalog: Catalog) -> None:
    report = make_report(title_id=None, title_name=None, label="MYSTERY")

    game = catalog.register_from_report(report)

    assert game.title == "MYSTERY"
    assert game.slug == "mystery"


def test_a_disc_with_no_label_at_all_is_still_named_something(
    catalog: Catalog,
) -> None:
    report = make_report(title_id=None, title_name=None, label="")

    game = catalog.register_from_report(report)

    assert game.title == "Unknown disc"


def test_lookup_by_fingerprint_finds_secondary_discs(catalog: Catalog) -> None:
    """Disc 2 of a set must lead back to the same game as disc 1."""
    game = catalog.register_from_report(make_report(fingerprint="fg1:" + "a" * 64))
    catalog.record_disc(
        make_report(fingerprint="fg1:" + "b" * 64), game_id=game.id, disc_number=2
    )

    found = catalog.by_fingerprint("fg1:" + "b" * 64)

    assert found is not None
    assert found.id == game.id


def test_recording_a_launch_bumps_the_count_and_logs_an_event(
    catalog: Catalog,
) -> None:
    catalog.upsert_game(slug="example", title="Example Game")

    catalog.record_launch("example")
    catalog.record_launch("example")

    game = catalog.by_slug("example")
    assert game is not None
    assert game.play_count == 2
    assert game.last_played_at is not None
    assert [e["kind"] for e in catalog.recent_events()] == ["launch", "launch"]


def test_deleting_a_game_removes_its_discs(catalog: Catalog) -> None:
    game = catalog.register_from_report(make_report())

    assert catalog.delete_game(game.slug) is True

    assert catalog.by_slug(game.slug) is None
    assert catalog.conn.execute("SELECT * FROM discs").fetchall() == []


def test_images_are_recorded_against_a_game(catalog: Catalog) -> None:
    game = catalog.upsert_game(slug="example", title="Example Game")

    catalog.record_image(
        path="/home/user/game.iso",
        sha256="f" * 64,
        size_bytes=700_000_000,
        rip_errors=0,
        game_id=game.id,
    )

    images = catalog.list_images(game.id)
    assert len(images) == 1
    assert images[0]["size_bytes"] == 700_000_000


# --------------------------------------------------------------------------- #
# Badges
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("playability", "installed", "expected"),
    [
        (Playability.GREEN, True, "ready"),
        (Playability.GREEN, False, "not-installed"),
        (Playability.AMBER, True, "needs-a-fix"),
        (Playability.RED, False, "blocked"),
        (Playability.RED, True, "blocked"),
        (Playability.UNKNOWN, True, "untested"),
    ],
)
def test_shelf_badge(playability: Playability, installed: bool, expected: str) -> None:
    game = GameRecord(
        id=1,
        slug="example",
        title="Example",
        playability=playability,
        prefix_path="/prefix" if installed else None,
        exe_path_win=r"C:\game.exe" if installed else None,
    )

    assert game.badge == expected


def test_the_empty_shelf_says_something_friendly() -> None:
    assert "Pop a disc in" in summarise([])


# --------------------------------------------------------------------------- #
# Launchers
# --------------------------------------------------------------------------- #


def game_for_launcher(**kwargs: object) -> GameRecord:
    defaults: dict[str, object] = {
        "id": 1,
        "slug": "example-game",
        "title": "Example Game",
        "prefix_path": "/home/user/.local/share/flashgames/prefixes/example-game",
        "exe_path_win": r"C:\Program Files\Example\game.exe",
        "wine_arch": WineArch.WIN32,
    }
    defaults.update(kwargs)
    return GameRecord(**defaults)  # type: ignore[arg-type]


def test_launch_script_pins_the_prefix_and_is_quiet() -> None:
    script = launch_script(game_for_launcher())

    assert "export WINEPREFIX=" in script
    # shlex.quote leaves a shell-safe token bare, which is correct here.
    assert "export WINEDEBUG=-all" in script
    assert "set -euo pipefail" in script


def test_launch_script_quotes_a_title_with_an_apostrophe() -> None:
    """A game called Bob's Quest must not produce a broken script."""
    game = game_for_launcher(
        slug="bob-s-quest", exe_path_win=r"C:\Games\Bob's Quest\bob.exe"
    )

    script = launch_script(game)

    # shlex.quote wraps it so the apostrophe cannot terminate the string early.
    assert "'C:\\Games\\Bob'\"'\"'s Quest\\bob.exe'" in script


def test_a_virtual_desktop_is_requested_through_explorer() -> None:
    script = launch_script(game_for_launcher(), virtual_desktop="640x480")

    assert "explorer /desktop=" in script
    assert "640x480" in script


def test_no_virtual_desktop_means_a_plain_wine_call() -> None:
    script = launch_script(game_for_launcher())

    assert "explorer /desktop=" not in script
    assert "exec wine " in script


def test_desktop_entry_names_the_game_and_sets_the_window_class() -> None:
    game = game_for_launcher()

    entry = desktop_entry(game, script=Path("/prefix/launch.sh"))

    assert "Name=Example Game" in entry
    assert "Categories=Game;" in entry
    # Without this the taskbar shows a generic Wine icon instead of the game.
    assert "StartupWMClass=game" in entry
    assert "X-FlashGames-Slug=example-game" in entry


def test_desktop_entry_survives_a_newline_in_the_title() -> None:
    game = game_for_launcher(title="Bad\nTitle")

    entry = desktop_entry(game, script=Path("/prefix/launch.sh"))

    # A raw newline would silently create a bogus key in the desktop file.
    assert "Name=Bad Title" in entry
    assert len([line for line in entry.splitlines() if line.startswith("Name=")]) == 1


def test_writing_launchers_produces_an_executable_script(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    game = game_for_launcher(prefix_path=str(tmp_path / "prefix"))

    launchers = write_launchers(game)

    assert launchers.script.exists()
    assert launchers.script.stat().st_mode & 0o111, "launch.sh must be executable"
    assert launchers.desktop.exists()
    assert launchers.desktop.name == "flashgames-example-game.desktop"

    remove_launchers(game.slug)
    assert not launchers.desktop.exists()


# --------------------------------------------------------------------------- #
# Disc-insert debouncing
# --------------------------------------------------------------------------- #


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_a_drive_reporting_twice_only_fires_once() -> None:
    """Drives spin up and announce themselves more than once (plan 5.4)."""
    clock = FakeClock()
    debouncer = Debouncer(clock=clock)
    event = DiscEvent(device="/dev/sr0", present=True)

    assert debouncer.should_fire(event) is True
    clock.advance(0.2)
    assert debouncer.should_fire(event) is False
    clock.advance(0.5)
    assert debouncer.should_fire(event) is False


def test_the_same_disc_fires_again_after_the_window() -> None:
    clock = FakeClock()
    debouncer = Debouncer(clock=clock)
    event = DiscEvent(device="/dev/sr0", present=True)

    assert debouncer.should_fire(event) is True
    clock.advance(DEBOUNCE_SECONDS + 0.1)
    assert debouncer.should_fire(event) is True


def test_an_eject_immediately_after_an_insert_is_not_swallowed() -> None:
    """Debouncing repeats must not hide a genuine opposite transition."""
    clock = FakeClock()
    debouncer = Debouncer(clock=clock)

    assert debouncer.should_fire(DiscEvent(device="/dev/sr0", present=True)) is True
    clock.advance(0.1)
    assert debouncer.should_fire(DiscEvent(device="/dev/sr0", present=False)) is True
    clock.advance(0.1)
    assert debouncer.should_fire(DiscEvent(device="/dev/sr0", present=True)) is True


def test_two_drives_are_tracked_separately() -> None:
    clock = FakeClock()
    debouncer = Debouncer(clock=clock)

    assert debouncer.should_fire(DiscEvent(device="/dev/sr0", present=True)) is True
    assert debouncer.should_fire(DiscEvent(device="/dev/sr1", present=True)) is True


def test_a_crashing_handler_does_not_take_the_watcher_down() -> None:
    from flashgames.library.watcher import PollingWatcher

    def explode(event: DiscEvent) -> None:
        raise RuntimeError("handler is broken")

    watcher = PollingWatcher(on_event=explode)
    watcher.dispatch(DiscEvent(device="/dev/sr0", present=True))  # must not raise


def test_catalog_uses_row_factory(catalog: Catalog) -> None:
    """Guards the assumption every from_row() makes."""
    assert catalog.conn.row_factory is sqlite3.Row
