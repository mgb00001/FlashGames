"""The application window and the flow between its pages.

Plan section 8's flow:

    Welcome → Health Check → [Fix it for me] → Setup → Disc Doctor loop → Shelf
                 ↑                                          │
                 └──────────── "Check another disc" ────────┘

An ``AdwViewStack`` rather than a wizard: every screen stays reachable from the
sidebar afterwards, which is what makes "I'll do this later" cheap to honour — the
user is dropped on the Shelf and can come back to any step whenever they like.
"""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gio, Gtk  # noqa: E402

from flashgames.core.log import get_logger  # noqa: E402
from flashgames.core.models import DiscReport, SystemReport  # noqa: E402
from flashgames.library.catalog import Catalog  # noqa: E402
from flashgames.ui.pages import (  # noqa: E402
    DiscDoctorPage,
    HealthCheckPage,
    SettingsPage,
    SetupPage,
    ShelfPage,
    VaultPage,
    WelcomePage,
)

__all__ = ["MainWindow"]

log = get_logger(__name__)


class MainWindow(Adw.ApplicationWindow):
    """The whole app: a sidebar of pages over a shared catalogue."""

    def __init__(self, application: Adw.Application, catalog: Catalog) -> None:
        super().__init__(application=application, title="FlashGames")
        self.set_default_size(980, 680)
        self.catalog = catalog
        self._report: SystemReport | None = None
        self._watcher: object | None = None

        self.stack = Adw.ViewStack()

        self.welcome = WelcomePage(on_start=lambda: self.show_page("health"))
        self.health = HealthCheckPage(
            on_fix=self._start_setup, on_skip=lambda: self.show_page("shelf")
        )
        self.setup = SetupPage(on_done=self._setup_finished)
        self.doctor = DiscDoctorPage(
            on_later=lambda: self.show_page("shelf"),
            on_install=self._install_disc,
            on_rip=lambda _r: self.show_page("vault"),
        )
        self.shelf = ShelfPage(catalog, on_check_disc=lambda: self.show_page("doctor"))
        self.vault = VaultPage(catalog)
        self.settings = SettingsPage(on_expert_changed=self._set_expert)

        for name, title, icon, page in (
            ("welcome", "Welcome", "go-home-symbolic", self.welcome),
            ("health", "Health Check", "emblem-ok-symbolic", self.health),
            ("setup", "Setup", "system-software-install-symbolic", self.setup),
            ("doctor", "Disc Doctor", "media-optical-symbolic", self.doctor),
            ("shelf", "Games", "applications-games-symbolic", self.shelf),
            ("vault", "Disc Vault", "drive-harddisk-symbolic", self.vault),
            ("settings", "Settings", "preferences-system-symbolic", self.settings),
        ):
            item = self.stack.add_titled(page, name, title)
            item.set_icon_name(icon)

        switcher = Adw.ViewSwitcher(
            stack=self.stack, policy=Adw.ViewSwitcherPolicy.WIDE
        )
        header = Adw.HeaderBar()
        header.set_title_widget(switcher)
        header.pack_end(self._menu_button())

        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(header)
        toolbar.set_content(self.shelf.toast_overlay)

        # The toast overlay wraps the stack so toasts float above every page.
        self.shelf.toast_overlay.set_child(self.stack)
        self.set_content(toolbar)

        bar = Adw.ViewSwitcherBar(stack=self.stack)
        bar.set_reveal(True)
        toolbar.add_bottom_bar(bar)

        self.show_page("welcome")

    def _menu_button(self) -> Gtk.MenuButton:
        menu = Gio.Menu()
        menu.append("Check another disc", "win.check-disc")
        menu.append("Re-run the health check", "win.recheck")
        menu.append("Export diagnostics", "win.diagnostics")
        button = Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu)
        button.update_property([Gtk.AccessibleProperty.LABEL], ["Main menu"])

        for name, callback in (
            ("check-disc", lambda *_: self.show_page("doctor")),
            ("recheck", lambda *_: self._recheck()),
            ("diagnostics", lambda *_: self.settings.export_bundle()),
        ):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", callback)
            self.add_action(action)
        return button

    # -- navigation ----------------------------------------------------------- #

    def show_page(self, name: str) -> None:
        self.stack.set_visible_child_name(name)
        if name == "health" and self.health.report is None:
            self.health.refresh()
        elif name == "shelf":
            self.shelf.refresh()
        elif name == "vault":
            self.vault.refresh()

    def _recheck(self) -> None:
        self.show_page("health")
        self.health.refresh()

    def _start_setup(self) -> None:
        report = self.health.report
        if report is None:
            return
        self._report = report
        self.setup.prepare(report)
        self.show_page("setup")

    def _setup_finished(self, ok: bool) -> None:
        log.info("setup finished ok=%s", ok)
        self.show_page("doctor")

    def _install_disc(self, report: DiscReport) -> None:
        """Register the disc on the Shelf, then let the user drive the installer."""
        self.catalog.register_from_report(report)
        self.shelf.refresh()
        self.show_page("shelf")
        self.shelf.toast(f"{report.title_name or 'That disc'} added to your games.")

    def _set_expert(self, enabled: bool) -> None:
        if self.health.report is not None:
            self.health.show_report(self.health.report)

    # -- disc insertion --------------------------------------------------------- #

    def start_watching_discs(self) -> None:
        """Subscribe to udisks2 so an inserted disc lights up its tile (plan 5.4)."""
        from flashgames.library.watcher import DiscEvent, make_watcher
        from flashgames.ui.tasks import on_main_thread

        def handle(event: DiscEvent) -> None:
            on_main_thread(self._disc_event, event)

        try:
            self._watcher = make_watcher(handle)
        except Exception:
            log.exception("could not start the disc watcher")

    def _disc_event(self, event: object) -> None:
        present = getattr(event, "present", False)
        if not present:
            return
        # Fast path (plan 5.4 step 2): the volume label alone, no full scan.
        from flashgames.disc.mount import current_mount_point

        device = getattr(event, "device", "/dev/sr0")
        mount_point = current_mount_point(device)
        label = getattr(event, "label", None) or (
            mount_point.name if mount_point else None
        )

        game = self.catalog.by_volume_label(label) if label else None
        self.shelf.on_disc_inserted(
            game.slug if game else None, game.title if game else None
        )

    def stop_watching_discs(self) -> None:
        watcher = self._watcher
        if watcher is not None and hasattr(watcher, "stop"):
            watcher.stop()
        self._watcher = None
