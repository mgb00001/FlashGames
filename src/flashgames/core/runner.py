"""Subprocess plumbing.

Two entry points: :func:`run` for the short, synchronous probes and :func:`arun`
for the long jobs (apt, ddrescue, wineboot) whose output drives a progress bar.
Both take a fixed argv list — never a shell string — and both log argv, exit code
and truncated output.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import shutil
import subprocess
import time
from collections.abc import Awaitable, Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from flashgames.core.log import get_logger, log_subprocess

__all__ = [
    "CommandError",
    "CommandResult",
    "ProgressEvent",
    "arun",
    "iter_ndjson",
    "run",
    "which",
]

log = get_logger(__name__)

DEFAULT_TIMEOUT = 30.0

LineSink = Callable[[str], None]
AsyncLineSink = Callable[[str], Awaitable[None] | None]


class CommandError(RuntimeError):
    """A command we required to succeed did not."""

    def __init__(self, result: CommandResult) -> None:
        self.result = result
        super().__init__(
            f"{' '.join(result.argv)} exited {result.returncode}: "
            f"{(result.stderr or result.stdout).strip()[:400]}"
        )


@dataclass(frozen=True, slots=True)
class CommandResult:
    """Outcome of one invocation."""

    argv: tuple[str, ...]
    returncode: int
    stdout: str = ""
    stderr: str = ""
    duration_s: float = 0.0
    timed_out: bool = False
    not_found: bool = False

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out and not self.not_found

    @property
    def output(self) -> str:
        """stdout, falling back to stderr for tools that report on the wrong pipe."""
        return self.stdout if self.stdout.strip() else self.stderr

    def json(self) -> Any:
        """Parse stdout as JSON. Returns ``None`` when it is not valid JSON."""
        try:
            return json.loads(self.stdout)
        except (ValueError, TypeError):
            return None

    def check(self) -> CommandResult:
        if not self.ok:
            raise CommandError(self)
        return self


def which(name: str) -> str | None:
    """Absolute path of ``name`` on PATH, or None. Wraps shutil for patchability."""
    return shutil.which(name)


def run(
    argv: Sequence[str],
    *,
    timeout: float = DEFAULT_TIMEOUT,
    env: Mapping[str, str] | None = None,
    cwd: str | None = None,
    stdin_text: str | None = None,
) -> CommandResult:
    """Run ``argv`` to completion, capturing output. Never raises on failure."""
    args = [str(a) for a in argv]
    started = time.monotonic()

    if which(args[0]) is None and "/" not in args[0]:
        log.debug("command not found: %s", args[0])
        return CommandResult(argv=tuple(args), returncode=127, not_found=True)

    try:
        completed = subprocess.run(
            args,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            env=dict(env) if env is not None else None,
            cwd=cwd,
            input=stdin_text,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        elapsed = time.monotonic() - started
        log.warning("timeout after %.1fs: %s", elapsed, " ".join(args))
        return CommandResult(
            argv=tuple(args),
            returncode=124,
            stdout=_decode(exc.stdout),
            stderr=_decode(exc.stderr),
            duration_s=elapsed,
            timed_out=True,
        )
    except OSError as exc:
        elapsed = time.monotonic() - started
        log.warning("could not execute %s: %s", " ".join(args), exc)
        return CommandResult(
            argv=tuple(args),
            returncode=126,
            stderr=str(exc),
            duration_s=elapsed,
            not_found=True,
        )

    result = CommandResult(
        argv=tuple(args),
        returncode=completed.returncode,
        stdout=completed.stdout or "",
        stderr=completed.stderr or "",
        duration_s=time.monotonic() - started,
    )
    log_subprocess(log, args, returncode=result.returncode, output=result.output)
    return result


def _decode(value: str | bytes | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return value


async def arun(
    argv: Sequence[str],
    *,
    on_stdout: AsyncLineSink | None = None,
    on_stderr: AsyncLineSink | None = None,
    timeout: float | None = None,
    env: Mapping[str, str] | None = None,
    cwd: str | None = None,
    stdin_text: str | None = None,
) -> CommandResult:
    """Run ``argv`` without blocking the UI, streaming output line by line.

    ``on_stdout`` / ``on_stderr`` are called for every complete line as it
    arrives; both may be sync or async. Output is also accumulated into the
    result. On timeout the child is terminated, then killed after 5 s.

    ``stdin_text`` is written to the child and its stdin then closed. The
    provisioning helper takes its plan this way so the plan never appears in an
    argv, where any process on the machine could read it out of ``/proc``.
    """
    args = [str(a) for a in argv]
    started = time.monotonic()

    if which(args[0]) is None and "/" not in args[0]:
        return CommandResult(argv=tuple(args), returncode=127, not_found=True)

    try:
        process = await asyncio.create_subprocess_exec(
            *args,
            stdin=asyncio.subprocess.PIPE if stdin_text is not None else None,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=dict(env) if env is not None else None,
            cwd=cwd,
        )
    except OSError as exc:
        return CommandResult(
            argv=tuple(args), returncode=126, stderr=str(exc), not_found=True
        )

    if stdin_text is not None and process.stdin is not None:
        # Plans are a few kilobytes, comfortably inside the pipe buffer, so this
        # cannot deadlock against a child that reads its input before writing.
        process.stdin.write(stdin_text.encode())
        with contextlib.suppress(BrokenPipeError, ConnectionResetError):
            await process.stdin.drain()
        process.stdin.close()

    out_lines: list[str] = []
    err_lines: list[str] = []

    async def pump(
        stream: asyncio.StreamReader | None,
        sink: AsyncLineSink | None,
        buffer: list[str],
    ) -> None:
        if stream is None:
            return
        # ddrescue overwrites its status line with \r and no newline, so read by
        # separator-agnostic chunks rather than readline().
        pending = ""
        while True:
            chunk = await stream.read(4096)
            if not chunk:
                break
            pending += chunk.decode("utf-8", "replace")
            pending = pending.replace("\r\n", "\n")
            while True:
                index = min(
                    (i for i in (pending.find("\n"), pending.find("\r")) if i != -1),
                    default=-1,
                )
                if index == -1:
                    break
                line, pending = pending[:index], pending[index + 1 :]
                buffer.append(line)
                if sink is not None:
                    outcome = sink(line)
                    if outcome is not None:
                        await outcome
        if pending:
            buffer.append(pending)
            if sink is not None:
                outcome = sink(pending)
                if outcome is not None:
                    await outcome

    pumps = asyncio.gather(
        pump(process.stdout, on_stdout, out_lines),
        pump(process.stderr, on_stderr, err_lines),
    )

    timed_out = False
    try:
        async with asyncio.timeout(timeout):
            await pumps
            await process.wait()
    except TimeoutError:
        timed_out = True
        pumps.cancel()
        await _terminate(process)

    result = CommandResult(
        argv=tuple(args),
        returncode=124 if timed_out else (process.returncode or 0),
        stdout="\n".join(out_lines),
        stderr="\n".join(err_lines),
        duration_s=time.monotonic() - started,
        timed_out=timed_out,
    )
    log_subprocess(log, args, returncode=result.returncode, output=result.output)
    return result


async def _terminate(process: asyncio.subprocess.Process) -> None:
    if process.returncode is not None:
        return
    process.terminate()
    try:
        async with asyncio.timeout(5):
            await process.wait()
    except TimeoutError:
        process.kill()
        await process.wait()


# --------------------------------------------------------------------------- #
# Progress protocol shared with the privileged helper (plan 4.1)
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class ProgressEvent:
    """One newline-delimited JSON event from the helper."""

    step: str
    state: str  # pending | running | done | failed | skipped
    pct: int = 0
    message: str = ""
    error: str | None = None
    hint: str | None = None
    duration_s: float | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def finished(self) -> bool:
        return self.state in ("done", "failed", "skipped")

    @classmethod
    def parse(cls, line: str) -> ProgressEvent | None:
        """Parse one NDJSON line, or return None if it is not an event."""
        line = line.strip()
        if not line.startswith("{"):
            return None
        try:
            payload = json.loads(line)
        except ValueError:
            return None
        if not isinstance(payload, dict) or "step" not in payload:
            return None
        known = {"step", "state", "pct", "message", "error", "hint", "duration_s"}
        extra = {k: v for k, v in payload.items() if k not in known}
        try:
            return cls(
                step=str(payload["step"]),
                state=str(payload.get("state", "running")),
                pct=int(payload.get("pct", 0)),
                message=str(payload.get("message", "")),
                error=_opt_str(payload.get("error")),
                hint=_opt_str(payload.get("hint")),
                duration_s=(
                    float(payload["duration_s"])
                    if payload.get("duration_s") is not None
                    else None
                ),
                extra=extra,
            )
        except (TypeError, ValueError):
            return None

    def to_line(self) -> str:
        payload: dict[str, Any] = {
            "step": self.step,
            "state": self.state,
            "pct": self.pct,
        }
        if self.message:
            payload["message"] = self.message
        if self.error is not None:
            payload["error"] = self.error
        if self.hint is not None:
            payload["hint"] = self.hint
        if self.duration_s is not None:
            payload["duration_s"] = round(self.duration_s, 1)
        payload.update(self.extra)
        return json.dumps(payload, separators=(",", ":"))


def _opt_str(value: Any) -> str | None:
    return None if value is None else str(value)


def iter_ndjson(lines: Sequence[str]) -> Iterator[ProgressEvent]:
    """Yield every parsable progress event from ``lines``, skipping noise."""
    for line in lines:
        event = ProgressEvent.parse(line)
        if event is not None:
            yield event
