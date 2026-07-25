"""Feature 1's screen: traffic lights, a headline verdict, and two buttons.

Plan section 3.4. The page renders a ``SystemReport`` and nothing more — the probing
itself is the headless ``probe`` layer, unchanged and shared with ``flashgames
doctor``.
"""

from __future__ import annotations

from collections.abc import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gtk  # noqa: E402

from flashgames.core.models import Status, SystemReport, Verdict  # noqa: E402
from flashgames.ui.tasks import run_async  # noqa: E402
from flashgames.ui.widgets import StepRow, VerdictCard  # noqa: E402

__all__ = ["HealthCheckPage"]

_VERDICT_CLASS = {
    Verdict.READY: "verdict-green",
    Verdict.READY_WITH_WARNINGS: "verdict-amber",
    Verdict.BLOCKED: "verdict-red",
}


class HealthCheckPage(Gtk.Box):
    """Shows what this computer can and cannot do."""

    def __init__(
        self,
        *,
        on_fix: Callable[[], None],
        on_skip: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.set_margin_top(18)
        self.set_margin_bottom(18)
        self.set_margin_start(18)
        self.set_margin_end(18)

        self.report: SystemReport | None = None
        self._on_fix = on_fix
        self._expert = False

        self._card = VerdictCard("Checking this computer…")
        self.append(self._card)

        self._group = Adw.PreferencesGroup()
        # Rows are tracked explicitly: PreferencesGroup.get_first_child() returns the
        # group's own internal box, not a row, so the usual
        # "while get_first_child(): remove(it)" loop never terminates.
        self._rows: list[Gtk.Widget] = []
        scroller = Gtk.ScrolledWindow(vexpand=True)
        scroller.set_child(self._group)
        self.append(scroller)

        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        buttons.set_halign(Gtk.Align.END)

        self._expert_toggle = Gtk.ToggleButton(label="Expert")
        self._expert_toggle.connect("toggled", self._on_expert_toggled)
        buttons.append(self._expert_toggle)

        self._copy = Gtk.Button(label="Copy report")
        self._copy.connect("clicked", self._on_copy)
        buttons.append(self._copy)

        if on_skip is not None:
            later = Gtk.Button(label="I'll do this later")
            later.add_css_class("flat")
            later.connect("clicked", lambda _b: on_skip())
            buttons.append(later)

        self._fix = Gtk.Button(label="Fix it for me")
        self._fix.add_css_class("suggested-action")
        self._fix.set_sensitive(False)
        self._fix.connect("clicked", lambda _b: self._on_fix())
        buttons.append(self._fix)

        self.append(buttons)

    # -- loading ------------------------------------------------------------ #

    def refresh(self) -> None:
        """Re-run the probes off the main thread."""
        self._card.set_verdict("Checking this computer…", "This takes a moment.")

        async def probe() -> SystemReport:
            from flashgames.probe.report import build_report

            return build_report()

        run_async(probe, on_done=self.show_report, on_error=self._on_error)

    def show_report(self, report: SystemReport) -> None:
        from flashgames.probe.report import summarise

        self.report = report
        self._card.set_verdict(report.verdict.headline, summarise(report))
        for name in _VERDICT_CLASS.values():
            self._card.remove_css_class(name)
        self._card.add_css_class(_VERDICT_CLASS[report.verdict])

        for row in self._rows:
            self._group.remove(row)
        self._rows = []
        for check in report.checks:
            row = StepRow(check, expert=self._expert)
            self._group.add(row)
            self._rows.append(row)

        needs_work = any(c.status is not Status.PASS for c in report.checks)
        self._fix.set_sensitive(needs_work)
        self._fix.set_label("Fix it for me" if needs_work else "Nothing to fix")

    def _on_error(self, exc: Exception) -> None:
        self._card.set_verdict(
            "Couldn't check this computer",
            "Something went wrong while looking at your system. "
            "The details are in the log file.",
        )

    # -- actions ------------------------------------------------------------- #

    def _on_expert_toggled(self, button: Gtk.ToggleButton) -> None:
        self._expert = button.get_active()
        if self.report is not None:
            self.show_report(self.report)

    def _on_copy(self, _button: Gtk.Button) -> None:
        if self.report is None:
            return
        display = Gdk.Display.get_default()
        if display is None:
            return
        display.get_clipboard().set(self.report.to_json())
        self._copy.set_label("Copied")
