"""Settings, including the support-bundle export from plan section 9."""

from __future__ import annotations

from collections.abc import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk  # noqa: E402

from flashgames.ui.tasks import run_async  # noqa: E402

__all__ = ["SettingsPage"]


class SettingsPage(Gtk.Box):
    def __init__(
        self,
        *,
        on_expert_changed: Callable[[bool], None] | None = None,
        on_retro_changed: Callable[[bool], None] | None = None,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.set_margin_top(18)
        self.set_margin_bottom(18)
        self.set_margin_start(18)
        self.set_margin_end(18)

        appearance = Adw.PreferencesGroup(title="Appearance")

        self._retro = Adw.SwitchRow(
            title="Retro look",
            subtitle="Scanlines and jewel-case tiles. Purely for fun; off by default.",
        )
        if on_retro_changed is not None:
            self._retro.connect(
                "notify::active",
                lambda row, _p: on_retro_changed(row.get_active()),
            )
        appearance.add(self._retro)
        self.append(appearance)

        advanced = Adw.PreferencesGroup(
            title="Advanced",
            description="For people who want to see what's happening underneath.",
        )

        self._expert = Adw.SwitchRow(
            title="Expert mode",
            subtitle="Show the commands FlashGames runs, and their output.",
        )
        if on_expert_changed is not None:
            self._expert.connect(
                "notify::active",
                lambda row, _p: on_expert_changed(row.get_active()),
            )
        advanced.add(self._expert)
        self.append(advanced)

        support = Adw.PreferencesGroup(
            title="Getting help",
            description=(
                "A diagnostics file contains your system report and recent logs, with "
                "your username removed. It never leaves your computer unless you send "
                "it to someone."
            ),
        )
        row = Adw.ActionRow(title="Export diagnostics")
        self._export = Gtk.Button(label="Save…")
        self._export.set_valign(Gtk.Align.CENTER)
        self._export.connect("clicked", lambda _b: self.export_bundle())
        row.add_suffix(self._export)
        support.add(row)

        privacy = Adw.ActionRow(
            title="No tracking",
            subtitle=(
                "FlashGames sends no usage data anywhere, and makes no network "
                "requests at startup."
            ),
        )
        privacy.set_subtitle_lines(3)
        support.add(privacy)
        self.append(support)

        self._status = Gtk.Label(label="", xalign=0, wrap=True)
        self._status.add_css_class("dim")
        self.append(self._status)

    @property
    def expert_enabled(self) -> bool:
        return bool(self._expert.get_active())

    def export_bundle(self) -> None:
        self._export.set_sensitive(False)
        self._status.set_label("Collecting diagnostics…")

        async def go() -> str:
            from flashgames.support import write_support_bundle

            return str(write_support_bundle())

        run_async(go, on_done=self._exported, on_error=self._export_failed)

    def _exported(self, path: str) -> None:
        self._export.set_sensitive(True)
        self._status.set_label(f"Saved to {path}")

    def _export_failed(self, exc: Exception) -> None:
        self._export.set_sensitive(True)
        self._status.set_label(
            "Couldn't write the diagnostics file. Check there's space in your Home "
            "folder."
        )
