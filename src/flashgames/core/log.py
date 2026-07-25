"""Structured logging with username redaction.

Logs are part of the support bundle, which users paste into issue trackers, so the
home-directory path and the username are scrubbed from every record before it is
written.
"""

from __future__ import annotations

import getpass
import logging
import logging.handlers
import os
import re
from pathlib import Path
from typing import Any

from flashgames.core.paths import paths

__all__ = [
    "ConsoleFormatter",
    "Redactor",
    "get_logger",
    "redact",
    "setup_logging",
]

_MAX_BYTES = 2 * 1024 * 1024
_BACKUP_COUNT = 5
_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"

_configured = False


def _username() -> str:
    try:
        return getpass.getuser()
    except Exception:
        return os.environ.get("USER") or os.environ.get("USERNAME") or ""


def _redaction_patterns() -> list[tuple[re.Pattern[str], str]]:
    patterns: list[tuple[re.Pattern[str], str]] = []
    home = str(Path.home())
    if home not in ("/", ""):
        patterns.append((re.compile(re.escape(home)), "~"))
    user = _username()
    if len(user) >= 3:  # 2-letter usernames match far too much unrelated text
        patterns.append((re.compile(rf"\b{re.escape(user)}\b"), "<user>"))
    return patterns


def redact(text: str) -> str:
    """Replace the home directory and username with placeholders."""
    for pattern, replacement in _redaction_patterns():
        text = pattern.sub(replacement, text)
    return text


class ConsoleFormatter(logging.Formatter):
    """Keeps stack traces out of the user's terminal.

    The plan is explicit that a user never sees a traceback. The full one still
    goes to the log file, and ``--verbose`` swaps this formatter out for the
    ordinary one so developers get it on screen.
    """

    def format(self, record: logging.LogRecord) -> str:
        exc_info, exc_text, stack_info = (
            record.exc_info,
            record.exc_text,
            record.stack_info,
        )
        record.exc_info = record.exc_text = record.stack_info = None
        try:
            return super().format(record)
        finally:
            record.exc_info, record.exc_text = exc_info, exc_text
            record.stack_info = stack_info


class Redactor(logging.Filter):
    """Scrub identifying paths from a record's rendered message."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.args:
            record.msg = record.getMessage()
            record.args = ()
        if isinstance(record.msg, str):
            record.msg = redact(record.msg)
        return True


def setup_logging(*, verbose: bool = False, to_file: bool = True) -> None:
    """Install the console and rotating-file handlers. Idempotent."""
    global _configured
    if _configured:
        return

    root = logging.getLogger("flashgames")
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    root.propagate = False
    redactor = Redactor()

    console = logging.StreamHandler()
    console.setLevel(logging.DEBUG if verbose else logging.WARNING)
    console_format = "%(levelname)s: %(message)s"
    console.setFormatter(
        logging.Formatter(console_format)
        if verbose
        else ConsoleFormatter(console_format)
    )
    console.addFilter(redactor)
    root.addHandler(console)

    if to_file:
        log_path = paths().log_file
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            file_handler = logging.handlers.RotatingFileHandler(
                log_path,
                maxBytes=_MAX_BYTES,
                backupCount=_BACKUP_COUNT,
                encoding="utf-8",
            )
        except OSError as exc:  # read-only home, full disk — never fatal
            root.warning("could not open log file %s: %s", log_path, exc)
        else:
            file_handler.setLevel(logging.DEBUG)
            file_handler.setFormatter(logging.Formatter(_FORMAT))
            file_handler.addFilter(redactor)
            root.addHandler(file_handler)

    _configured = True


def get_logger(name: str) -> logging.Logger:
    """Return a child of the app logger. ``name`` is usually ``__name__``."""
    suffix = name.removeprefix("flashgames.").removeprefix("flashgames")
    return logging.getLogger(f"flashgames.{suffix}" if suffix else "flashgames")


def log_subprocess(
    logger: logging.Logger,
    argv: list[str],
    *,
    returncode: int,
    output: str = "",
    limit: int = 2000,
) -> None:
    """Record one subprocess invocation: argv, exit code, truncated output."""
    trimmed = (
        output
        if len(output) <= limit
        else output[:limit] + f"… (+{len(output) - limit} bytes)"
    )
    level = logging.INFO if returncode == 0 else logging.WARNING
    logger.log(level, "exec %s -> %d\n%s", " ".join(argv), returncode, trimmed.rstrip())


def reset_for_tests() -> None:
    """Tear down handlers so a test can reconfigure logging."""
    global _configured
    root = logging.getLogger("flashgames")
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()
    _configured = False


def context(**fields: Any) -> str:
    """Render key=value pairs for a log line, redacted."""
    return redact(" ".join(f"{k}={v!r}" for k, v in fields.items()))
