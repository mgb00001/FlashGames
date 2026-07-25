"""Feature 2a's screen: one progress card, one password prompt.

Plan section 8's Setup screen. The page computes a plan, shows it in plain English
*before* the polkit dialog appears (so the prompt is never a surprise), then streams
the helper's progress events into a single card.
"""

from __future__ import annotations

from collections.abc import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk  # noqa: E402

from flashgames.core.models import SystemReport  # noqa: E402
from flashgames.core.runner import ProgressEvent  # noqa: E402
from flashgames.provision.invoke import ProvisionRun  # noqa: E402
from flashgames.provision.plan import ProvisionPlan  # noqa: E402
from flashgames.ui.tasks import on_main_thread, run_async  # noqa: E402
from flashgames.ui.widgets import ProgressCard  # noqa: E402

__all__ = ["SetupPage"]

#: Friendly running commentary, keyed by step id (plan section 8).
COMMENTARY = {
    "add_i386": "Teaching Linux to run 32-bit programs…",
    "install_wine_key": "Checking the download is genuine…",
    "add_wine_sources": "Finding the right version of Wine…",
    "apt_update": "Seeing what's available…",
    "install_wine": "Teaching Linux to speak Windows…",
    "install_extras": "Adding the bits Windows games expect…",
    "install_tools": "Adding the disc-copying tools…",
    "add_cdrom_group": "Getting permission to read discs…",
    "verify": "Double-checking everything landed…",
}


class SetupPage(Gtk.Box):
    def __init__(
        self,
        *,
        on_done: Callable[[bool], None],
        usb_kit: str | None = None,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.set_margin_top(18)
        self.set_margin_bottom(18)
        self.set_margin_start(18)
        self.set_margin_end(18)

        self._on_done = on_done
        self._usb_kit = usb_kit
        self.plan: ProvisionPlan | None = None

        self._card = ProgressCard("Setting your computer up")
        self.append(self._card)

        self._steps = Gtk.Label(label="", wrap=True, xalign=0)
        self._steps.add_css_class("dim")
        self.append(self._steps)

        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        buttons.set_halign(Gtk.Align.END)
        self._later = Gtk.Button(label="I'll do this later")
        self._later.add_css_class("flat")
        self._later.connect("clicked", lambda _b: self._on_done(False))
        buttons.append(self._later)

        self._start = Gtk.Button(label="Start")
        self._start.add_css_class("suggested-action")
        self._start_handler = self._start.connect("clicked", lambda _b: self.start())
        buttons.append(self._start)
        self.append(buttons)

    def prepare(self, report: SystemReport) -> None:
        """Compute the plan and describe it before asking for anything."""
        import getpass
        import grp
        import os

        from flashgames.provision.plan import compute_plan

        try:
            user: str | None = getpass.getuser()
            groups: frozenset[str] | None = frozenset(
                grp.getgrgid(gid).gr_name for gid in os.getgroups()
            )
        except (KeyError, OSError):
            user, groups = None, None

        self.plan = compute_plan(
            report, usb_kit=self._usb_kit, user=user, groups=groups
        )

        if self.plan.is_empty:
            self._card.finish("Everything is already installed. Nothing to do.")
            self._start.set_visible(False)
            self._later.set_label("Continue")
            return

        lines = [
            f"{index}. {step.label}" for index, step in enumerate(self.plan.steps, 1)
        ]
        notes = "\n".join(self.plan.notes)
        self._steps.set_label(
            "FlashGames will:\n"
            + "\n".join(lines)
            + "\n\nYou'll be asked for your password once."
            + (f"\n\n{notes}" if notes else "")
        )

    def start(self) -> None:
        if self.plan is None or self.plan.is_empty:
            self._on_done(True)
            return

        self._start.set_sensitive(False)
        self._card.set_progress(0, "Asking for permission…")
        plan = self.plan

        def handle(event: ProgressEvent) -> None:
            on_main_thread(self._apply_event, event)

        async def go() -> ProvisionRun:
            from flashgames.provision.invoke import run_plan

            return await run_plan(plan, on_event=handle)

        run_async(go, on_done=self._finished, on_error=self._failed)

    def _apply_event(self, event: ProgressEvent) -> None:
        friendly = COMMENTARY.get(event.step, event.message or event.step)
        if event.state == "running":
            self._card.set_progress(event.pct, event.message or friendly)
        elif event.state in ("done", "skipped"):
            self._card.append_log(f"{event.step}: {event.message}")
        elif event.state == "failed":
            self._card.append_log(f"{event.step}: {event.error}")

    def _finished(self, outcome: ProvisionRun) -> None:
        self._card.finish(outcome.message)
        self._start.set_sensitive(True)
        self._start.set_label("Continue")
        # Repoint the button: it started the run, now it moves the flow along.
        self._start.disconnect(self._start_handler)
        self._start_handler = self._start.connect(
            "clicked", lambda _b: self._on_done(outcome.ok)
        )

    def _failed(self, exc: Exception) -> None:
        self._card.finish(
            "Something went wrong while setting up. You can carry on and try again "
            "later — nothing is broken."
        )
        self._start.set_sensitive(True)
