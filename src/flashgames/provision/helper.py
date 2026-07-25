"""The privileged side of setup, invoked once via pkexec.

    pkexec /usr/libexec/flashgames-helper --plan -

Contract with the caller:

* the plan arrives as JSON on stdin (``--plan -``) or in a file, and is re-validated
  here against the whitelist in :mod:`flashgames.provision.actions` — the GUI is not
  trusted, even though it wrote the plan;
* **stdout carries newline-delimited progress events and nothing else**, so the
  caller can parse it without heuristics. Diagnostics go to stderr;
* every step is idempotent: it inspects the machine and reports ``skipped`` rather
  than repeating work;
* the exit code is 0 when every required step succeeded, 1 otherwise.

The GUI never runs as root — design principle 2. This module is the only part of
FlashGames that does, which is why it is small, has no GTK import, and accepts no
command strings from anybody.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, TextIO

from flashgames.core.runner import ProgressEvent
from flashgames.provision.actions import STATE_FILE, PlanRejected
from flashgames.provision.plan import ProvisionPlan, ProvisionStep
from flashgames.provision.steps import HANDLERS, Context, StepFailed

__all__ = ["Emitter", "execute_plan", "main"]


class Emitter:
    """Writes progress events as NDJSON, flushing so the caller sees them live."""

    def __init__(self, stream: TextIO | None = None) -> None:
        self.stream = stream if stream is not None else sys.stdout
        self.events: list[ProgressEvent] = []

    def emit(self, event: ProgressEvent) -> None:
        self.events.append(event)
        self.stream.write(event.to_line() + "\n")
        self.stream.flush()


def _load_state(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _save_state(path: Path, state: dict[str, Any], *, dry_run: bool) -> None:
    """Record completed steps so a later run can report what already happened."""
    if dry_run:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
        temporary.replace(path)
    except OSError as exc:
        # Losing the bookkeeping file must not fail an otherwise good install; the
        # steps re-detect real state anyway.
        print(f"could not write {path}: {exc}", file=sys.stderr)


def execute_plan(
    plan: ProvisionPlan,
    *,
    emitter: Emitter,
    dry_run: bool = False,
    state_path: Path | None = None,
    context: Context | None = None,
) -> int:
    """Run every step in order. Returns a process exit code.

    A failed step stops the run unless it is marked ``optional``, because later
    steps generally depend on earlier ones — installing winetricks is pointless if
    apt itself is broken. An optional step that fails is reported and skipped past.

    ``context`` is injectable so a test can supply one whose commands fail on
    demand, without patching module attributes.
    """
    state = _load_state(state_path) if state_path is not None else {}
    # A hand-edited or corrupted state file may hold anything here; replace it
    # rather than trusting its shape.
    stored = state.get("completed")
    completed: dict[str, Any] = stored if isinstance(stored, dict) else {}
    state["completed"] = completed

    if context is None:
        context = Context(dry_run=dry_run, offline=plan.offline)
    if plan.usb_kit:
        context.usb_kit = Path(plan.usb_kit)

    failures = 0

    for step in plan.steps:
        context.on_progress = _progress_sink(emitter, step)
        started = time.monotonic()
        emitter.emit(
            ProgressEvent(step=step.id, state="running", pct=0, message=step.label)
        )

        handler = HANDLERS.get(step.action)
        if handler is None:
            # Unreachable via a validated plan; belt and braces because this is root.
            emitter.emit(
                ProgressEvent(
                    step=step.id,
                    state="failed",
                    error=f"no handler for {step.action}",
                    hint="This version of FlashGames can't perform that step.",
                )
            )
            failures += 1
            break

        try:
            outcome = handler(context, step)
        except StepFailed as exc:
            emitter.emit(
                ProgressEvent(
                    step=step.id,
                    state="failed",
                    pct=100,
                    error=str(exc),
                    hint=exc.hint,
                    duration_s=time.monotonic() - started,
                )
            )
            if step.optional:
                continue
            failures += 1
            break
        except Exception as exc:  # root must never dump a traceback at the user
            emitter.emit(
                ProgressEvent(
                    step=step.id,
                    state="failed",
                    pct=100,
                    error=f"{type(exc).__name__}: {exc}",
                    hint="Something unexpected went wrong. The log has the detail.",
                    duration_s=time.monotonic() - started,
                )
            )
            print(f"{step.id}: {type(exc).__name__}: {exc}", file=sys.stderr)
            failures += 1
            break

        emitter.emit(
            ProgressEvent(
                step=step.id,
                state="skipped" if outcome.skipped else "done",
                pct=100,
                message=outcome.message or step.label,
                duration_s=time.monotonic() - started,
            )
        )
        completed[step.id] = {
            "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "skipped": outcome.skipped,
        }

    if state_path is not None:
        _save_state(state_path, state, dry_run=dry_run)

    return 1 if failures else 0


def _progress_sink(emitter: Emitter, step: ProvisionStep) -> Callable[[int, str], None]:
    def sink(pct: int, message: str) -> None:
        emitter.emit(
            ProgressEvent(step=step.id, state="running", pct=pct, message=message)
        )

    return sink


def _read_plan(source: str) -> str:
    if source == "-":
        return sys.stdin.read()
    return Path(source).read_text(encoding="utf-8")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="flashgames-helper",
        description=(
            "Privileged setup steps for FlashGames. Not intended to be run by hand; "
            "the app invokes it through pkexec."
        ),
    )
    parser.add_argument(
        "--plan",
        required=True,
        metavar="FILE",
        help="plan JSON to execute, or '-' to read it from stdin",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print the exact command sequence without changing anything",
    )
    parser.add_argument(
        "--state",
        metavar="FILE",
        default=STATE_FILE,
        help=f"where to record completed steps (default: {STATE_FILE})",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        plan = ProvisionPlan.from_json(_read_plan(args.plan))
    except PlanRejected as exc:
        # A rejected plan is a bug or an attack, never something to guess through.
        print(f"refusing this plan: {exc}", file=sys.stderr)
        Emitter().emit(
            ProgressEvent(
                step="validate",
                state="failed",
                error=str(exc),
                hint="FlashGames asked for something setup isn't allowed to do.",
            )
        )
        return 2
    except OSError as exc:
        print(f"could not read the plan: {exc}", file=sys.stderr)
        return 2

    if not args.dry_run and os.geteuid() != 0:
        print(
            "flashgames-helper needs to run as root. The app normally starts it "
            "through pkexec; use --dry-run to see what it would do.",
            file=sys.stderr,
        )
        return 2

    if plan.is_empty:
        return 0

    return execute_plan(
        plan,
        emitter=Emitter(),
        dry_run=args.dry_run,
        state_path=Path(args.state),
    )


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
