"""Reusable widgets: verdict cards, check rows, game tiles, progress cards.

Departure from the plan's layout, recorded in DECISIONS.md section 8: the plan lists
``ui/widgets/`` as a directory. These four widgets total a couple of hundred lines
and are always used together, so they live in one module rather than four files of
thirty lines each.

Accessibility is not decoration here. Every actionable widget gets an accessible
label, because a status conveyed only by a green square is invisible to a screen
reader and to about one man in twelve.
"""

from __future__ import annotations

from collections.abc import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk  # noqa: E402

from flashgames.core.models import CheckResult, Playability, Status  # noqa: E402
from flashgames.library.catalog import GameRecord  # noqa: E402

__all__ = ["GameTile", "ProgressCard", "StepRow", "VerdictCard", "status_badge"]

_STATUS_CLASS = {
    Status.PASS: "badge-pass",
    Status.WARN: "badge-warn",
    Status.FAIL: "badge-fail",
    Status.UNKNOWN: "badge-unknown",
}

_STATUS_WORD = {
    Status.PASS: "OK",
    Status.WARN: "Check",
    Status.FAIL: "Problem",
    Status.UNKNOWN: "Unknown",
}

_PLAYABILITY_CLASS = {
    Playability.GREEN: "verdict-green",
    Playability.AMBER: "verdict-amber",
    Playability.RED: "verdict-red",
    Playability.UNKNOWN: "verdict-unknown",
}

_BADGE_TEXT = {
    "ready": "Ready",
    "needs-a-fix": "Needs a fix",
    "blocked": "Blocked",
    "not-installed": "Insert disc",
    "untested": "Not checked yet",
}


def status_badge(status: Status) -> Gtk.Label:
    """A coloured pill. The word matters more than the colour."""
    label = Gtk.Label(label=_STATUS_WORD[status])
    label.add_css_class("badge")
    label.add_css_class(_STATUS_CLASS[status])
    label.set_valign(Gtk.Align.CENTER)
    return label


class StepRow(Adw.ActionRow):
    """One line of the Health Check: label, detail, badge, and an Expert toggle."""

    def __init__(self, check: CheckResult, *, expert: bool = False) -> None:
        super().__init__()
        self.check = check
        self.set_title(check.label)
        self.set_subtitle(check.detail)
        self.set_subtitle_lines(3)
        self.add_suffix(status_badge(check.status))

        # Screen readers get the whole story, not just the title.
        self.update_property(
            [Gtk.AccessibleProperty.LABEL],
            [f"{check.label}: {_STATUS_WORD[check.status]}. {check.detail}"],
        )

        if check.remediation and check.status is not Status.PASS:
            hint = Gtk.Label(label=check.remediation, wrap=True, xalign=0)
            hint.add_css_class("dim")
            self.add_row(hint) if hasattr(self, "add_row") else None

        self._expert_row: Gtk.Widget | None = None
        if expert and check.raw:
            self.show_expert(True)

    def show_expert(self, visible: bool) -> None:
        """Reveal the raw probe output, for people who want it (plan 0.1)."""
        if not visible or not self.check.raw:
            return
        import json

        text = json.dumps(self.check.raw, indent=2, default=str)
        view = Gtk.Label(label=text, wrap=True, xalign=0, selectable=True)
        view.add_css_class("expert-output")
        self.add_suffix(view)
        self._expert_row = view


class VerdictCard(Gtk.Box):
    """The headline card at the top of the Health Check and the Disc Doctor."""

    def __init__(self, headline: str, detail: str = "", css_class: str = "") -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.add_css_class("verdict-card")
        if css_class:
            self.add_css_class(css_class)

        self._headline = Gtk.Label(label=headline, wrap=True, xalign=0)
        self._headline.add_css_class("verdict-headline")
        self.append(self._headline)

        self._detail = Gtk.Label(label=detail, wrap=True, xalign=0)
        self._detail.set_visible(bool(detail))
        self.append(self._detail)

        self.update_property(
            [Gtk.AccessibleProperty.LABEL], [f"{headline} {detail}".strip()]
        )

    def set_verdict(self, headline: str, detail: str = "") -> None:
        self._headline.set_label(headline)
        self._detail.set_label(detail)
        self._detail.set_visible(bool(detail))
        self.update_property(
            [Gtk.AccessibleProperty.LABEL], [f"{headline} {detail}".strip()]
        )

    @classmethod
    def for_playability(cls, playability: Playability, detail: str = "") -> VerdictCard:
        return cls(
            headline=playability.summary.capitalize(),
            detail=detail,
            css_class=_PLAYABILITY_CLASS[playability],
        )


class ProgressCard(Gtk.Box):
    """A single progress card with running commentary and a collapsed log.

    Plan section 8's Setup screen: one card, a friendly message, and the raw log
    tucked behind an expander rather than shoved in the user's face.
    """

    def __init__(self, title: str) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.add_css_class("verdict-card")

        heading = Gtk.Label(label=title, xalign=0)
        heading.add_css_class("verdict-headline")
        self.append(heading)

        self._message = Gtk.Label(label="Getting ready…", wrap=True, xalign=0)
        self.append(self._message)

        self._bar = Gtk.ProgressBar()
        self._bar.set_show_text(False)
        self.append(self._bar)

        self._log_buffer = Gtk.TextBuffer()
        view = Gtk.TextView(buffer=self._log_buffer, editable=False, monospace=True)
        view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        scroller = Gtk.ScrolledWindow(min_content_height=160)
        scroller.set_child(view)

        self._expander = Gtk.Expander(label="Show the details")
        self._expander.set_child(scroller)
        self.append(self._expander)

    def set_progress(self, pct: int, message: str) -> None:
        self._message.set_label(message)
        if pct <= 0:
            self._bar.pulse()
        else:
            self._bar.set_fraction(max(0.0, min(1.0, pct / 100)))
        # Announce progress to assistive technology as it changes.
        self.update_property([Gtk.AccessibleProperty.LABEL], [message])

    def append_log(self, line: str) -> None:
        end = self._log_buffer.get_end_iter()
        self._log_buffer.insert(end, line + "\n")

    def finish(self, message: str) -> None:
        self._bar.set_fraction(1.0)
        self._message.set_label(message)


class GameTile(Gtk.Box):
    """One game on the Shelf: cover, title, badge, and a big Play button."""

    def __init__(
        self,
        game: GameRecord,
        *,
        on_play: Callable[[GameRecord], None] | None = None,
        on_open: Callable[[GameRecord], None] | None = None,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.game = game
        self.add_css_class("game-tile")
        self.set_size_request(160, -1)

        cover = Gtk.Picture()
        cover.add_css_class("cover-placeholder")
        cover.set_can_shrink(True)
        if game.cover_path:
            cover.set_filename(game.cover_path)
        self.append(cover)

        title = Gtk.Label(label=game.title, wrap=True, xalign=0, max_width_chars=18)
        title.add_css_class("game-title")
        self.append(title)

        badge = Gtk.Label(label=_BADGE_TEXT.get(game.badge, game.badge))
        badge.add_css_class("badge")
        badge.add_css_class(_badge_css(game.badge))
        badge.set_halign(Gtk.Align.START)
        self.append(badge)

        self.play_button = Gtk.Button(label="Play")
        self.play_button.add_css_class("suggested-action")
        self.play_button.set_sensitive(game.is_playable)
        if on_play is not None:
            self.play_button.connect("clicked", lambda _b: on_play(game))
        self.append(self.play_button)

        if not game.is_playable and on_open is not None:
            details = Gtk.Button(label="What's needed?")
            details.add_css_class("flat")
            details.connect("clicked", lambda _b: on_open(game))
            self.append(details)

        played = (
            f"played {game.play_count} times" if game.play_count else "never played"
        )
        self.update_property(
            [Gtk.AccessibleProperty.LABEL],
            [f"{game.title}. {_BADGE_TEXT.get(game.badge, '')}. {played}."],
        )

    def highlight(self) -> None:
        """Pulse when this game's disc goes into the drive (plan 5.4)."""
        self.add_css_class("disc-inserted")

    def clear_highlight(self) -> None:
        self.remove_css_class("disc-inserted")


def _badge_css(badge: str) -> str:
    return {
        "ready": "badge-pass",
        "needs-a-fix": "badge-warn",
        "blocked": "badge-fail",
    }.get(badge, "badge-unknown")
