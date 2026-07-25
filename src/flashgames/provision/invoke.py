"""The unprivileged caller: hand a plan to the helper and follow its progress.

Plan section 4.1 wants exactly one authorisation prompt for the whole run, which is
what ``auth_admin_keep`` on the polkit action buys. This module is what the GUI and
``flashgames setup`` both drive, so the terminal path and the button path share the
same code and the same event stream.

The plan goes to the helper on **stdin**, not as an argument and not via a temporary
file: an argv is world-readable through ``/proc``, and a temp file has to be created,
chmodded and cleaned up correctly to avoid a symlink race. A pipe has neither
problem.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from flashgames.core.log import get_logger
from flashgames.core.runner import ProgressEvent, arun
from flashgames.provision.plan import ProvisionPlan

__all__ = [
    "HELPER_PATH",
    "POLKIT_ACTION",
    "ProvisionRun",
    "helper_argv",
    "run_plan",
]

log = get_logger(__name__)

#: Installed by the .deb, root:root 0755 (plan 7.3).
HELPER_PATH = "/usr/libexec/flashgames-helper"

POLKIT_ACTION = "org.flashgames.provision"

EventSink = Callable[[ProgressEvent], None]


@dataclass
class ProvisionRun:
    """The outcome of one helper invocation."""

    returncode: int = 0
    events: list[ProgressEvent] = field(default_factory=list)
    cancelled: bool = False
    helper_missing: bool = False

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.cancelled and not self.helper_missing

    @property
    def failures(self) -> list[ProgressEvent]:
        return [e for e in self.events if e.state == "failed"]

    @property
    def message(self) -> str:
        """One plain-English line about how the run went."""
        if self.helper_missing:
            return (
                "The setup helper isn't installed. Install FlashGames from the .deb "
                "package and setup will be able to run."
            )
        if self.cancelled:
            return "Setup was cancelled — nothing was changed."
        failed = self.failures
        if failed:
            first = failed[0]
            return first.hint or first.error or "A setup step didn't finish."
        if self.ok:
            done = sum(1 for e in self.events if e.state == "done")
            skipped = sum(1 for e in self.events if e.state == "skipped")
            if done == 0 and skipped:
                return "Everything setup needed was already in place."
            return f"Setup finished — {done} step{'s' if done != 1 else ''} completed."
        return "Setup didn't finish."


def find_helper(explicit: str | None = None) -> str | None:
    """Locate the helper: the installed path, then PATH, then None."""
    if explicit:
        return explicit if Path(explicit).exists() else None
    if Path(HELPER_PATH).exists():
        return HELPER_PATH
    return shutil.which("flashgames-helper")


def helper_argv(
    helper: str,
    *,
    privileged: bool = True,
    dry_run: bool = False,
) -> list[str]:
    """Build the argv for one helper invocation.

    Kept separate and pure so a test can assert the exact command line without
    running anything — including that ``--plan -`` is used, so the plan never
    appears in argv.
    """
    argv: list[str] = []
    if privileged:
        argv.append("pkexec")
    argv.extend([helper, "--plan", "-"])
    if dry_run:
        argv.append("--dry-run")
    return argv


#: pkexec's exit code when the user dismisses the password dialog.
PKEXEC_DISMISSED = 126
PKEXEC_NOT_AUTHORISED = 127


async def run_plan(
    plan: ProvisionPlan,
    *,
    on_event: EventSink | None = None,
    helper: str | None = None,
    privileged: bool = True,
    dry_run: bool = False,
    timeout: float | None = 3600.0,
) -> ProvisionRun:
    """Execute ``plan`` through the helper, reporting events as they arrive.

    ``on_event`` is called for every progress event, which is how the GUI drives its
    progress card and how the CLI prints its running commentary.
    """
    outcome = ProvisionRun()

    if plan.is_empty:
        return outcome

    resolved = find_helper(helper)
    if resolved is None:
        outcome.helper_missing = True
        outcome.returncode = 2
        return outcome

    argv = helper_argv(resolved, privileged=privileged, dry_run=dry_run)

    def on_stdout(line: str) -> None:
        event = ProgressEvent.parse(line)
        if event is None:
            if line.strip():
                log.debug("helper: %s", line)
            return
        outcome.events.append(event)
        if on_event is not None:
            on_event(event)

    def on_stderr(line: str) -> None:
        if line.strip():
            log.warning("helper stderr: %s", line)

    result = await arun(
        argv,
        on_stdout=on_stdout,
        on_stderr=on_stderr,
        timeout=timeout,
        stdin_text=plan.to_json(indent=None),
    )

    outcome.returncode = result.returncode
    if result.returncode in (PKEXEC_DISMISSED, PKEXEC_NOT_AUTHORISED) and not (
        outcome.events
    ):
        # No events at all plus one of pkexec's own codes means we never got past
        # the authorisation dialog, which is a cancellation and not a failure.
        outcome.cancelled = True
    return outcome


def format_event(event: ProgressEvent) -> str | None:
    """A terminal-friendly line for an event, or None when there is nothing to say."""
    if event.state == "running" and event.pct == 0:
        return f"  {event.message}"
    if event.state == "done":
        return f"  ✓ {event.message}"
    if event.state == "skipped":
        return f"  · {event.message}"
    if event.state == "failed":
        detail = event.error or "didn't finish"
        lines = [f"  ✗ {detail}"]
        if event.hint:
            lines.append(f"    {event.hint}")
        return "\n".join(lines)
    return None


def plan_steps_preview(plan: ProvisionPlan) -> Sequence[str]:
    """Labels only — what the user sees before deciding to authorise."""
    return [step.label for step in plan.steps]
