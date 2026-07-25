"""The payoff screen: tiles, play counts, and the disc-insert highlight.

Plan sections 5.3 and 5.4. The empty state is a call to action rather than a blank
grid, and inserting a disc that matches a tile scrolls it into view and pulses it.
"""

from __future__ import annotations

from collections.abc import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk  # noqa: E402

from flashgames.library.catalog import Catalog, GameRecord  # noqa: E402
from flashgames.ui.tasks import run_async  # noqa: E402
from flashgames.ui.widgets import GameTile  # noqa: E402

__all__ = ["ShelfPage"]

SORT_MODES = ("Recently played", "Alphabetical", "Needs attention")


class ShelfPage(Gtk.Box):
    def __init__(
        self,
        catalog: Catalog,
        *,
        on_check_disc: Callable[[], None],
        on_game_detail: Callable[[GameRecord], None] | None = None,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.set_margin_top(18)
        self.set_margin_bottom(18)
        self.set_margin_start(18)
        self.set_margin_end(18)

        self.catalog = catalog
        self._on_game_detail = on_game_detail
        self._tiles: dict[str, GameTile] = {}

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._summary = Gtk.Label(label="", xalign=0, hexpand=True)
        header.append(self._summary)

        self._sort = Gtk.DropDown.new_from_strings(list(SORT_MODES))
        self._sort.connect("notify::selected", lambda *_: self.refresh())
        self._sort.update_property(
            [Gtk.AccessibleProperty.LABEL], ["Sort the games list"]
        )
        header.append(self._sort)

        check = Gtk.Button(label="Check another disc")
        check.connect("clicked", lambda _b: on_check_disc())
        header.append(check)
        self.append(header)

        self._flow = Gtk.FlowBox()
        self._flow.set_valign(Gtk.Align.START)
        self._flow.set_max_children_per_line(6)
        self._flow.set_selection_mode(Gtk.SelectionMode.NONE)
        self._flow.set_row_spacing(12)
        self._flow.set_column_spacing(12)

        self._scroller = Gtk.ScrolledWindow(vexpand=True)
        self._scroller.set_child(self._flow)

        self._empty = Adw.StatusPage(
            icon_name="media-optical-symbolic",
            title="No games yet",
            description=(
                "Put a game disc in the drive and press Check another disc. "
                "FlashGames will do the rest."
            ),
        )

        self._stack = Gtk.Stack()
        self._stack.add_named(self._scroller, "grid")
        self._stack.add_named(self._empty, "empty")
        self._stack.set_vexpand(True)
        self.append(self._stack)

        self._toasts = Adw.ToastOverlay()

        self.refresh()

    @property
    def toast_overlay(self) -> Adw.ToastOverlay:
        return self._toasts

    def refresh(self) -> None:
        from flashgames.library.catalog import summarise

        games = self._sorted(self.catalog.list_games())
        self._summary.set_label(summarise(games))

        while (child := self._flow.get_first_child()) is not None:
            self._flow.remove(child)
        self._tiles.clear()

        for game in games:
            tile = GameTile(game, on_play=self._play, on_open=self._on_game_detail)
            self._tiles[game.slug] = tile
            self._flow.append(tile)

        self._stack.set_visible_child_name("grid" if games else "empty")

    def _sorted(self, games: list[GameRecord]) -> list[GameRecord]:
        mode = SORT_MODES[self._sort.get_selected()]
        if mode == "Alphabetical":
            return sorted(games, key=lambda g: g.title.lower())
        if mode == "Needs attention":
            order = {"needs-a-fix": 0, "blocked": 1, "not-installed": 2}
            return sorted(games, key=lambda g: (order.get(g.badge, 9), g.title.lower()))
        return sorted(
            games, key=lambda g: (g.last_played_at or "", g.title), reverse=True
        )

    # -- actions -------------------------------------------------------------- #

    def _play(self, game: GameRecord) -> None:
        if not game.is_playable or game.prefix_path is None:
            return
        from pathlib import Path

        self.catalog.record_launch(game.slug)
        self.toast(f"Starting {game.title}…")
        exe = game.exe_path_win
        prefix = Path(game.prefix_path)
        assert exe is not None

        async def go() -> None:
            from flashgames.library.installer import launch_game

            await launch_game(prefix, exe, arch=game.wine_arch, slug=game.slug)

        run_async(go, on_done=lambda _r: self.refresh())

    def toast(self, message: str, *, action: str | None = None) -> Adw.Toast:
        toast = Adw.Toast(title=message, timeout=5)
        if action:
            toast.set_button_label(action)
        self._toasts.add_toast(toast)
        return toast

    # -- disc insertion (plan 5.4) --------------------------------------------- #

    def highlight_game(self, slug: str) -> bool:
        """Scroll a tile into view and pulse it. Returns whether it was found."""
        tile = self._tiles.get(slug)
        if tile is None:
            return False
        for other in self._tiles.values():
            other.clear_highlight()
        tile.highlight()
        parent = tile.get_parent()
        if parent is not None:
            parent.grab_focus()
        return True

    def on_disc_inserted(self, slug: str | None, title: str | None) -> None:
        """Respond to a disc arriving: highlight a match, or offer to check it."""
        if slug is not None and self.highlight_game(slug):
            self.toast(f"{title} is in the drive. Ready to play?", action="Play now")
        else:
            self.toast("New disc detected. Check it out?", action="Check disc")
