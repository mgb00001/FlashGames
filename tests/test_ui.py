"""UI smoke tests — plan section 10's last row.

*"Smoke tests under xvfb-run: app launches, each page constructs, no GTK
criticals."* That is exactly what this does, and no more. These are not a substitute
for looking at the thing; they catch the class of bug where a page references a
widget property that does not exist, which is otherwise only discovered by a user.

Criticals are made fatal by CI rather than captured here — see the ``no_criticals``
fixture for why. Running the suite locally without ``G_DEBUG=fatal-criticals`` will
still catch broken widget code, just not a stray warning.
"""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest

from flashgames.core.db import open_library
from flashgames.core.models import (
    CheckResult,
    DiscReport,
    DiscScan,
    Finding,
    Playability,
    Status,
    SystemReport,
)
from flashgames.library.catalog import Catalog

gi = pytest.importorskip("gi", reason="PyGObject is not installed")

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk  # noqa: E402

pytestmark = pytest.mark.skipif(
    not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")),
    reason="needs a display; CI runs this under xvfb-run",
)


@pytest.fixture(scope="module", autouse=True)
def gtk_initialised() -> None:
    Adw.init()


@pytest.fixture
def no_criticals() -> Iterator[None]:
    """Marker fixture for tests that must not provoke a GTK critical.

    Detection is not done in-process. ``GLib.log_set_writer_func`` replaces GLib's
    log writer for the whole process and crashed the interpreter outright when it
    was tried here, which is a spectacularly bad trade for a test helper. The
    standard mechanism is used instead: CI runs pytest with
    ``G_DEBUG=fatal-criticals`` under ``xvfb-run``, so a critical aborts the run and
    is impossible to miss. This fixture marks which tests that guarantee applies to.
    """
    yield


@pytest.fixture
def catalog() -> Catalog:
    return Catalog(open_library(":memory:"))


def make_application(application_id: str) -> Adw.Application:
    """An application that is ready to have windows added to it.

    ``register()`` emits ``GApplication::startup``. Without it, constructing a
    window against a fresh Application produces "New application windows must be
    added after the GApplication::startup signal has been emitted" — which the real
    app never hits, because it builds its window inside ``do_activate``.
    """
    app = Adw.Application(application_id=application_id)
    app.register(None)
    return app


def make_system_report() -> SystemReport:
    return SystemReport.from_checks(
        [
            CheckResult(
                key="cpu",
                label="Processor",
                status=Status.PASS,
                detail="4 cores",
                raw={"cores": 4},
            ),
            CheckResult(
                key="wine",
                label="Windows compatibility layer",
                status=Status.WARN,
                detail="Not installed yet",
                remediation="Setup can install it.",
            ),
        ],
        generated_at="2026-07-25T00:00:00+00:00",
        app_version="test",
    )


def make_disc_report(playability: Playability = Playability.RED) -> DiscReport:
    return DiscReport(
        scan=DiscScan(
            root="/media/user/GAMEDISC",
            fingerprint="fg1:" + "a" * 64,
            volume_label="Sims2EP1_1",
            file_count=1916,
        ),
        findings=(
            Finding(
                scheme="safedisc", confidence=0.99, evidence=("file 00000001.TMP",)
            ),
        ),
        playability=playability,
        explanation="This disc uses SafeDisc copy protection.",
        title_name="The Sims 2: University",
        title_id="the-sims-2-university",
    )


# --------------------------------------------------------------------------- #
# Widgets
# --------------------------------------------------------------------------- #


def test_every_check_status_renders_a_badge(no_criticals: object) -> None:
    from flashgames.ui.widgets import status_badge

    for status in Status:
        badge = status_badge(status)
        # The word carries the meaning; colour alone fails for colour-blind users.
        assert badge.get_label()


def test_a_check_row_shows_its_detail(no_criticals: object) -> None:
    from flashgames.ui.widgets import StepRow

    check = CheckResult(
        key="ram", label="Memory", status=Status.PASS, detail="7.6 GB installed"
    )
    row = StepRow(check)

    assert row.get_title() == "Memory"
    assert row.get_subtitle() == "7.6 GB installed"


def test_a_verdict_card_can_be_updated(no_criticals: object) -> None:
    from flashgames.ui.widgets import VerdictCard

    card = VerdictCard("Checking…")
    card.set_verdict("All good", "Nothing to worry about")

    assert card.has_css_class("verdict-card")


def test_a_game_tile_disables_play_when_the_game_is_not_installed(
    no_criticals: object, catalog: Catalog
) -> None:
    from flashgames.ui.widgets import GameTile

    game = catalog.upsert_game(slug="example", title="Example Game")
    tile = GameTile(game)

    assert not tile.play_button.get_sensitive()


def test_a_progress_card_accepts_progress_and_log_lines(no_criticals: object) -> None:
    from flashgames.ui.widgets import ProgressCard

    card = ProgressCard("Setting up")
    card.set_progress(42, "Unpacking wine-stable…")
    card.append_log("apt-get install -y winehq-stable")
    card.finish("Done")


# --------------------------------------------------------------------------- #
# Pages
# --------------------------------------------------------------------------- #


def test_welcome_page_constructs(no_criticals: object) -> None:
    from flashgames.ui.pages import WelcomePage

    WelcomePage(on_start=lambda: None)


def test_health_check_page_renders_a_report(no_criticals: object) -> None:
    from flashgames.ui.pages import HealthCheckPage

    page = HealthCheckPage(on_fix=lambda: None)
    page.show_report(make_system_report())

    assert page.report is not None
    # A machine with a WARN has something to fix, so the button must be live.
    assert page._fix.get_sensitive()


def test_health_check_offers_nothing_to_fix_on_a_clean_machine(
    no_criticals: object,
) -> None:
    from flashgames.ui.pages import HealthCheckPage

    report = SystemReport.from_checks(
        [CheckResult(key="cpu", label="Processor", status=Status.PASS, detail="fine")],
        generated_at="2026-07-25T00:00:00+00:00",
        app_version="test",
    )
    page = HealthCheckPage(on_fix=lambda: None)
    page.show_report(report)

    assert not page._fix.get_sensitive()


def test_setup_page_describes_the_plan_before_asking_for_a_password(
    no_criticals: object,
) -> None:
    from flashgames.ui.pages import SetupPage

    page = SetupPage(on_done=lambda _ok: None)
    page.prepare(make_system_report())

    assert page.plan is not None
    text = page._steps.get_label()
    # The user must know a prompt is coming before it appears.
    assert "password" in text.lower()


def test_disc_doctor_page_shows_a_red_verdict_and_its_evidence(
    no_criticals: object,
) -> None:
    from flashgames.ui.pages import DiscDoctorPage

    page = DiscDoctorPage(on_later=lambda: None)
    page._show(make_disc_report())

    assert page.report is not None
    assert page._card.has_css_class("verdict-red")
    assert page._evidence.get_visible()


def test_disc_doctor_handles_no_disc_without_complaining(no_criticals: object) -> None:
    from flashgames.ui.pages import DiscDoctorPage

    page = DiscDoctorPage(on_later=lambda: None)
    page._show(None)  # must not raise


def test_shelf_shows_the_empty_state_with_no_games(
    no_criticals: object, catalog: Catalog
) -> None:
    from flashgames.ui.pages import ShelfPage

    page = ShelfPage(catalog, on_check_disc=lambda: None)

    assert page._stack.get_visible_child_name() == "empty"


def test_shelf_shows_tiles_once_there_are_games(
    no_criticals: object, catalog: Catalog
) -> None:
    from flashgames.ui.pages import ShelfPage

    catalog.upsert_game(slug="example", title="Example Game")
    page = ShelfPage(catalog, on_check_disc=lambda: None)

    assert page._stack.get_visible_child_name() == "grid"
    assert "example" in page._tiles


def test_inserting_a_known_disc_highlights_its_tile(
    no_criticals: object, catalog: Catalog
) -> None:
    """Plan section 5.4's payoff moment."""
    from flashgames.ui.pages import ShelfPage

    catalog.upsert_game(slug="example", title="Example Game")
    page = ShelfPage(catalog, on_check_disc=lambda: None)

    assert page.highlight_game("example") is True
    assert page._tiles["example"].has_css_class("disc-inserted")


def test_an_unknown_disc_does_not_pretend_to_match(
    no_criticals: object, catalog: Catalog
) -> None:
    from flashgames.ui.pages import ShelfPage

    page = ShelfPage(catalog, on_check_disc=lambda: None)

    assert page.highlight_game("not-a-game") is False
    page.on_disc_inserted(None, None)  # falls back to the "new disc" toast


def test_vault_hides_burning_when_the_drive_cannot_write(
    no_criticals: object, catalog: Catalog
) -> None:
    from flashgames.imaging.burn import BurnCapability
    from flashgames.ui.pages import VaultPage

    page = VaultPage(catalog, capability=BurnCapability(can_write_cd=False))

    assert not page.capability.can_burn


def test_settings_page_constructs(no_criticals: object) -> None:
    from flashgames.ui.pages import SettingsPage

    page = SettingsPage()

    assert page.expert_enabled is False


# --------------------------------------------------------------------------- #
# The window
# --------------------------------------------------------------------------- #


def test_the_window_builds_every_page_and_starts_on_welcome(
    no_criticals: object, catalog: Catalog
) -> None:
    from flashgames.ui.window import MainWindow

    app = make_application("org.flashgames.Test")
    window = MainWindow(app, catalog)

    assert window.stack.get_visible_child_name() == "welcome"
    for name in ("welcome", "health", "setup", "doctor", "shelf", "vault", "settings"):
        assert window.stack.get_child_by_name(name) is not None, name

    window.destroy()


def test_navigating_between_pages_works(no_criticals: object, catalog: Catalog) -> None:
    from flashgames.ui.window import MainWindow

    app = make_application("org.flashgames.Test2")
    window = MainWindow(app, catalog)

    for name in ("shelf", "vault", "settings", "doctor"):
        window.show_page(name)
        assert window.stack.get_visible_child_name() == name

    window.destroy()


def test_the_stylesheet_is_valid_css(no_criticals: object) -> None:
    """A malformed rule is silently ignored by GTK, so parse it explicitly."""
    from importlib import resources

    css = resources.files("flashgames.ui").joinpath("style.css").read_text()
    provider = Gtk.CssProvider()
    errors: list[str] = []
    provider.connect(
        "parsing-error", lambda _p, _section, error: errors.append(str(error))
    )
    provider.load_from_data(css.encode("utf-8"))

    assert not errors, f"style.css has errors: {errors}"
