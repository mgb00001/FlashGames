"""The GTK application entry point — ``flashgames-gui``.

Kept deliberately small. It wires up the application object, loads the stylesheet,
opens the library, cleans up any loop devices a previous run leaked, and installs a
crash handler that shows a dialog rather than dying silently (plan section 9).

The CLI in :mod:`flashgames.cli` never imports this module, so FlashGames stays
usable over SSH on a machine with no GTK installed at all.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence
from typing import Any

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, Gtk  # noqa: E402

from flashgames import __version__  # noqa: E402
from flashgames.core.log import get_logger, setup_logging  # noqa: E402
from flashgames.core.paths import APP_ID, paths  # noqa: E402

__all__ = ["FlashGamesApp", "main"]

log = get_logger(__name__)


class FlashGamesApp(Adw.Application):
    def __init__(self) -> None:
        super().__init__(
            application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE
        )
        self.window: Any = None
        self.usb_kit: str | None = None
        self.add_main_option(
            "usb-kit",
            0,
            0,
            2,  # GLib.OptionArg.STRING
            "Path to a FlashGames USB kit, used as an offline package source",
            "DIR",
        )

    # -- lifecycle -------------------------------------------------------------- #

    def do_command_line(self, command_line: Gio.ApplicationCommandLine) -> int:
        options = command_line.get_options_dict().end().unpack()
        kit = options.get("usb-kit")
        if isinstance(kit, str):
            self.usb_kit = kit
        self.activate()
        return 0

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        _load_styles()
        _cleanup_leftovers()

    def do_activate(self) -> None:
        if self.window is None:
            from flashgames.core.db import open_library
            from flashgames.library.catalog import Catalog
            from flashgames.ui.window import MainWindow

            resolved = paths()
            resolved.ensure_dirs()
            catalog = Catalog(open_library(resolved.database))

            self.window = MainWindow(self, catalog)
            self.window.start_watching_discs()
            self.window.connect("close-request", self._on_close)

        self.window.present()

    def _on_close(self, window: Any) -> bool:
        window.stop_watching_discs()
        return False


def _load_styles() -> None:
    """Load style.css from the installed package data."""
    from importlib import resources

    display = Gdk.Display.get_default()
    if display is None:  # headless; nothing to style
        return
    try:
        css = resources.files("flashgames.ui").joinpath("style.css").read_text()
    except (OSError, ModuleNotFoundError):
        log.warning("stylesheet not found; using the Adwaita defaults")
        return

    provider = Gtk.CssProvider()
    provider.load_from_data(css.encode("utf-8"))
    Gtk.StyleContext.add_provider_for_display(
        display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )


def _cleanup_leftovers() -> None:
    """Detach loop devices a previous run left behind (plan section 6.2)."""
    try:
        from flashgames.imaging.isomount import cleanup_orphans

        cleaned = cleanup_orphans()
        if cleaned:
            log.info("cleaned up %d leftover loop device(s)", len(cleaned))
    except Exception:
        log.exception("could not clean up loop devices")


def _install_crash_handler(app: FlashGamesApp) -> None:
    """Show a dialog on an unhandled exception rather than vanishing."""
    previous = sys.excepthook

    def hook(kind: type[BaseException], value: BaseException, traceback: Any) -> None:
        log.error("unhandled exception", exc_info=(kind, value, traceback))
        window = app.window
        if window is None:
            previous(kind, value, traceback)
            return
        dialog = Adw.MessageDialog(
            transient_for=window,
            heading="Something went wrong",
            body=(
                "FlashGames hit a problem it didn't expect. Nothing on your computer "
                "has been damaged. If this keeps happening, export the diagnostics "
                "file from Settings and send it to whoever is helping you."
            ),
        )
        dialog.add_response("close", "Close")
        dialog.add_response("diagnostics", "Export diagnostics")
        dialog.set_default_response("close")
        dialog.connect(
            "response",
            lambda _d, response: (
                window.settings.export_bundle() if response == "diagnostics" else None
            ),
        )
        dialog.present()

    sys.excepthook = hook


def main(argv: Sequence[str] | None = None) -> int:
    setup_logging()
    log.info("FlashGames %s starting", __version__)
    app = FlashGamesApp()
    _install_crash_handler(app)
    return app.run(list(argv) if argv is not None else sys.argv)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
