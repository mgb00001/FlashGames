"""The first screen: one sentence, one big button (plan section 8)."""

from __future__ import annotations

from collections.abc import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk  # noqa: E402

__all__ = ["WelcomePage"]


class WelcomePage(Gtk.Box):
    def __init__(self, *, on_start: Callable[[], None]) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.set_valign(Gtk.Align.CENTER)
        self.set_halign(Gtk.Align.CENTER)

        status = Adw.StatusPage(
            icon_name="media-optical-symbolic",
            title="Play your old game discs",
            description=(
                "Put a CD-ROM game in the drive and FlashGames will work out what it "
                "needs, set it up, and add it to your games list. You never have to "
                "open a terminal."
            ),
        )

        button = Gtk.Button(label="Let's get started")
        button.add_css_class("suggested-action")
        button.add_css_class("pill")
        button.set_halign(Gtk.Align.CENTER)
        button.connect("clicked", lambda _b: on_start())
        button.update_property(
            [Gtk.AccessibleProperty.LABEL],
            ["Get started: check this computer and set it up"],
        )

        status.set_child(button)
        self.append(status)
