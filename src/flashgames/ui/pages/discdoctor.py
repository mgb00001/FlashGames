"""Feature 2b's screen: the friendly disc loop.

Plan section 4.2: *"Pop in a disc and I'll take a look."* One card per disc, a big
verdict badge, the game's name if we know it, and **at most three** suggested
actions. A persistent "I'll do this later" is always visible.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk  # noqa: E402

from flashgames.core.models import (  # noqa: E402
    Action,
    ActionKind,
    DiscReport,
    Playability,
)
from flashgames.ui.tasks import run_async  # noqa: E402
from flashgames.ui.widgets import VerdictCard  # noqa: E402

__all__ = ["DiscDoctorPage"]

MAX_ACTIONS_SHOWN = 3


class DiscDoctorPage(Gtk.Box):
    def __init__(
        self,
        *,
        on_later: Callable[[], None],
        on_install: Callable[[DiscReport], None] | None = None,
        on_rip: Callable[[DiscReport], None] | None = None,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.set_margin_top(18)
        self.set_margin_bottom(18)
        self.set_margin_start(18)
        self.set_margin_end(18)

        self._on_install = on_install
        self._on_rip = on_rip
        self.report: DiscReport | None = None

        self._card = VerdictCard(
            "Pop a disc in and I'll take a look",
            "It takes about a minute. You can do this later if you'd rather.",
        )
        self.append(self._card)

        self._detail = Gtk.Label(label="", wrap=True, xalign=0)
        self.append(self._detail)

        self._actions = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.append(self._actions)

        self._evidence = Adw.PreferencesGroup(title="What we found")
        self._evidence.set_visible(False)
        # See healthcheck.py: a PreferencesGroup's first child is its internal box,
        # so its rows have to be tracked rather than walked.
        self._evidence_rows: list[Gtk.Widget] = []
        scroller = Gtk.ScrolledWindow(vexpand=True)
        scroller.set_child(self._evidence)
        self.append(scroller)

        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        buttons.set_halign(Gtk.Align.END)

        later = Gtk.Button(label="I'll do this later")
        later.add_css_class("flat")
        later.connect("clicked", lambda _b: on_later())
        buttons.append(later)

        self._check = Gtk.Button(label="Check this disc")
        self._check.add_css_class("suggested-action")
        self._check.connect("clicked", lambda _b: self.scan_current_disc())
        buttons.append(self._check)
        self.append(buttons)

    # -- scanning ------------------------------------------------------------ #

    def scan_current_disc(self, mount_point: Path | None = None) -> None:
        self._check.set_sensitive(False)
        self._card.set_verdict("Reading the disc…", "This takes about a minute.")

        async def work() -> DiscReport | None:
            from flashgames.disc.mount import find_mounted_disc
            from flashgames.disc.scan import scan_disc
            from flashgames.disc.verdict import build_disc_report
            from flashgames.titledb.loader import load_bundled

            root = mount_point or find_mounted_disc()
            if root is None:
                return None
            scan = scan_disc(str(root), device="/dev/sr0")
            return build_disc_report(scan, database=load_bundled())

        run_async(work, on_done=self._show, on_error=self._failed)

    def _show(self, report: DiscReport | None) -> None:
        self._check.set_sensitive(True)
        if report is None:
            self._card.set_verdict(
                "No disc found",
                "Put a game disc in the drive and press Check this disc.",
            )
            return

        self.report = report
        name = report.title_name or report.scan.volume_label or "This disc"
        self._card.set_verdict(f"{name} — {report.playability.summary}")
        for css in ("verdict-green", "verdict-amber", "verdict-red", "verdict-unknown"):
            self._card.remove_css_class(css)
        self._card.add_css_class(
            {
                Playability.GREEN: "verdict-green",
                Playability.AMBER: "verdict-amber",
                Playability.RED: "verdict-red",
                Playability.UNKNOWN: "verdict-unknown",
            }[report.playability]
        )
        self._detail.set_label(report.explanation)
        self._render_actions(report)
        self._render_evidence(report)

    def _failed(self, exc: Exception) -> None:
        self._check.set_sensitive(True)
        self._card.set_verdict(
            "Couldn't read that disc",
            "It may be dirty, scratched, or not a game disc. Give it a wipe and try "
            "again.",
        )

    # -- rendering ------------------------------------------------------------ #

    def _render_actions(self, report: DiscReport) -> None:
        while (child := self._actions.get_first_child()) is not None:
            self._actions.remove(child)

        for action in report.actions[:MAX_ACTIONS_SHOWN]:
            self._actions.append(self._action_button(action, report))

        if report.playability is not Playability.RED and self._on_install is not None:
            install = Gtk.Button(label="Install this game")
            install.add_css_class("suggested-action")
            install.connect("clicked", lambda _b: self._on_install(report))
            self._actions.append(install)

    def _action_button(self, action: Action, report: DiscReport) -> Gtk.Widget:
        button = Gtk.Button(label=action.label)
        button.set_tooltip_text(action.detail or None)
        button.update_property(
            [Gtk.AccessibleProperty.LABEL],
            [f"{action.label}. {action.detail}".strip()],
        )

        if action.kind is ActionKind.RIP_TO_ISO and self._on_rip is not None:
            button.connect("clicked", lambda _b: self._on_rip(report))
        elif action.url:
            url = action.url
            button.connect("clicked", lambda _b: self._open(url))
        else:
            button.set_sensitive(False)
        return button

    def _open(self, url: str) -> None:
        launcher = Gtk.UriLauncher(uri=url)
        launcher.launch(self.get_root(), None, None, None)

    def _render_evidence(self, report: DiscReport) -> None:
        for row in self._evidence_rows:
            self._evidence.remove(row)
        self._evidence_rows = []
        if not report.findings:
            self._evidence.set_visible(False)
            return
        self._evidence.set_visible(True)
        for finding in report.findings:
            row = Adw.ActionRow(
                title=finding.scheme,
                subtitle=f"{finding.confidence:.0%} sure — "
                + "; ".join(finding.evidence[:3]),
            )
            row.set_subtitle_lines(3)
            self._evidence.add(row)
            self._evidence_rows.append(row)
