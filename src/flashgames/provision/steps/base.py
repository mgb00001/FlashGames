"""The execution seam shared by every provisioning step.

``Context`` is what makes plan section 10's requirement testable — *"run the helper
against a --dry-run flag that logs instead of executing; assert the exact command
sequence"*. In dry-run mode nothing is executed and nothing is written; every argv
and every would-be file write is recorded on :attr:`Context.journal` for a test to
assert against.
"""

from __future__ import annotations

import subprocess
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from flashgames.core.runner import CommandResult, run

if TYPE_CHECKING:
    from flashgames.provision.plan import ProvisionStep

__all__ = [
    "Context",
    "Handler",
    "StepFailed",
    "StepOutcome",
]


class StepFailed(RuntimeError):
    """A step did not succeed. ``hint`` is shown to the user, never a traceback."""

    def __init__(self, message: str, *, hint: str | None = None) -> None:
        super().__init__(message)
        self.hint = hint


@dataclass(frozen=True, slots=True)
class StepOutcome:
    """What a handler did. ``skipped`` means it was already satisfied."""

    skipped: bool = False
    message: str = ""


#: Non-interactive apt, and a C locale so output parsing is not translated.
APT_ENV: Mapping[str, str] = {
    "DEBIAN_FRONTEND": "noninteractive",
    "LC_ALL": "C",
    "PATH": "/usr/sbin:/usr/bin:/sbin:/bin",
}


@dataclass
class Context:
    """Everything a step is allowed to do to the machine."""

    dry_run: bool = False
    offline: bool = False
    usb_kit: Path | None = None
    #: Called with (pct, message) so a long step can report progress mid-flight.
    on_progress: Callable[[int, str], None] | None = None
    #: Ordered record of every command and file write, real or simulated.
    journal: list[str] = field(default_factory=list)
    #: Overridable for tests: returns the CommandResult for an argv.
    runner: Callable[[Sequence[str], float], CommandResult] | None = None

    # -- commands ---------------------------------------------------------- #

    def run(
        self,
        argv: Sequence[str],
        *,
        timeout: float = 300.0,
        on_line: Callable[[str], None] | None = None,
    ) -> CommandResult:
        """Run a command, or record it and return success when dry-running.

        With ``on_line`` the child's output is consumed as it arrives, so apt's
        "Setting up …" lines become progress events while the install is still
        running rather than all at once when it finishes.
        """
        args = [str(a) for a in argv]
        self.journal.append("run: " + " ".join(args))
        if self.dry_run:
            return CommandResult(argv=tuple(args), returncode=0)
        if self.runner is not None:
            return self.runner(args, timeout)
        if on_line is None:
            return run(args, timeout=timeout, env=dict(APT_ENV))
        return self._run_streaming(args, timeout=timeout, on_line=on_line)

    def _run_streaming(
        self,
        args: list[str],
        *,
        timeout: float,
        on_line: Callable[[str], None],
    ) -> CommandResult:
        started = time.monotonic()
        collected: list[str] = []
        try:
            process = subprocess.Popen(
                args,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                errors="replace",
                bufsize=1,
                env=dict(APT_ENV),
            )
        except OSError as exc:
            return CommandResult(
                argv=tuple(args), returncode=126, stderr=str(exc), not_found=True
            )

        assert process.stdout is not None
        with process:
            for line in process.stdout:
                stripped = line.rstrip("\n")
                collected.append(stripped)
                on_line(stripped)
            try:
                process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                return CommandResult(
                    argv=tuple(args),
                    returncode=124,
                    stdout="\n".join(collected),
                    duration_s=time.monotonic() - started,
                    timed_out=True,
                )

        return CommandResult(
            argv=tuple(args),
            returncode=process.returncode or 0,
            stdout="\n".join(collected),
            duration_s=time.monotonic() - started,
        )

    def run_checked(
        self,
        argv: Sequence[str],
        *,
        timeout: float = 300.0,
        hint: str | None = None,
        on_line: Callable[[str], None] | None = None,
    ) -> CommandResult:
        """As :meth:`run`, but raise :class:`StepFailed` on a non-zero exit."""
        result = self.run(argv, timeout=timeout, on_line=on_line)
        if not result.ok:
            detail = (result.stderr or result.stdout).strip().splitlines()
            first = detail[-1] if detail else f"exit code {result.returncode}"
            raise StepFailed(first, hint=hint)
        return result

    # -- filesystem -------------------------------------------------------- #

    def write_file(self, path: Path, content: str, *, mode: int = 0o644) -> None:
        """Write a config file, or record the intent when dry-running."""
        self.journal.append(f"write: {path} ({len(content)} bytes, mode {mode:o})")
        if self.dry_run:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        path.chmod(mode)

    def read_file(self, path: Path) -> str | None:
        """Text contents of ``path``, or None.

        Returns None for a binary file rather than raising: ``/etc/apt/keyrings``
        holds binary GPG keys, and a step that merely wants to know whether one is
        already there must not die trying to decode it.
        """
        if self.dry_run:
            return None
        try:
            return path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return None

    def exists(self, path: Path) -> bool:
        """Whether ``path`` is present.

        Dry-run deliberately answers False for everything. A dry run is meant to
        show the full sequence of work on a machine that has none of it yet, which
        makes the output deterministic and the same on every machine — otherwise the
        command sequence a test asserts would depend on whatever apt sources the
        developer happens to have configured.
        """
        if self.dry_run:
            return False
        return path.exists()

    def file_size(self, path: Path) -> int:
        """Size of ``path`` in bytes, or 0 when absent. Safe for binary files."""
        if self.dry_run:
            return 0
        try:
            return path.stat().st_size
        except OSError:
            return 0

    def download(self, url: str, dest: Path, *, timeout: float = 30.0) -> None:
        """Fetch ``url`` to ``dest``. Recorded, not performed, when dry-running."""
        self.journal.append(f"download: {url} -> {dest}")
        if self.dry_run:
            return
        # Imported here so the module stays importable where urllib is stubbed.
        import urllib.request

        if not url.startswith("https://"):
            msg = f"refusing to download over a non-HTTPS URL: {url}"
            raise StepFailed(msg)
        try:
            with urllib.request.urlopen(url, timeout=timeout) as response:  # noqa: S310
                payload = response.read()
        except OSError as exc:
            msg = f"could not download {url}: {exc}"
            raise StepFailed(
                msg,
                hint=(
                    "Check the internet connection, or run setup from a FlashGames "
                    "USB kit, which doesn't need one."
                ),
            ) from exc
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(payload)
        dest.chmod(0o644)

    # -- progress ---------------------------------------------------------- #

    def progress(self, pct: int, message: str) -> None:
        if self.on_progress is not None:
            self.on_progress(max(0, min(100, pct)), message)


class Handler(Protocol):
    """The signature every step module exposes."""

    def __call__(self, ctx: Context, step: ProvisionStep) -> StepOutcome: ...
