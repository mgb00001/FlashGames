"""The support bundle — plan section 9.

A zip the user can send to whoever is helping them: the system report, the recent
log, the database *schema* (not its contents), and the last few disc reports.

Two rules make this safe to hand over:

* **The username is redacted** from every path, everywhere, including inside the log
  and inside the JSON. ``/home/mark/…`` becomes ``/home/USER/…``.
* **No file contents from outside the app's own directories** are included. The
  library database contributes its schema and row counts, not the rows themselves,
  because a game's install path is the user's business.
"""

from __future__ import annotations

import datetime as dt
import getpass
import json
import re
import zipfile
from pathlib import Path
from typing import Any

from flashgames import __version__
from flashgames.core.log import get_logger
from flashgames.core.paths import paths

__all__ = ["build_bundle_contents", "redact", "write_support_bundle"]

log = get_logger(__name__)

MAX_LOG_BYTES = 512_000
MAX_DISC_REPORTS = 3

#: A bare SQL identifier, for the one place a table name must be interpolated.
_IDENTIFIER = re.compile(r"\A[A-Za-z_][A-Za-z0-9_]*\Z")


def _username() -> str | None:
    try:
        name = getpass.getuser()
    except (KeyError, OSError):
        return None
    return name or None


def redact(text: str, *, username: str | None = None) -> str:
    """Replace the user's name in paths with ``USER``.

    Applied to everything in the bundle. A short or very common username (``a``,
    ``user``) is skipped rather than replaced everywhere it happens to appear in a
    word, which would mangle the log without protecting anything.
    """
    name = username if username is not None else _username()
    if not name or len(name) < 3:
        return text
    return re.sub(rf"(?<![\w]){re.escape(name)}(?![\w])", "USER", text)


def _system_report_json() -> str:
    from flashgames.probe.report import build_report

    return build_report().to_json()


def _log_tail() -> str:
    path = paths().log_file
    try:
        data = path.read_bytes()
    except OSError:
        return "(no log file)"
    return data[-MAX_LOG_BYTES:].decode("utf-8", "replace")


def _database_summary() -> str:
    """Schema and row counts only — never the rows themselves."""
    from flashgames.core.db import connect

    database = paths().database
    if not database.exists():
        return json.dumps({"database": "not created yet"}, indent=2)

    payload: dict[str, Any] = {"path": "<data>/library.db", "tables": {}}
    try:
        conn = connect(database, read_only=True)
    except Exception as exc:
        return json.dumps({"error": f"{type(exc).__name__}: {exc}"}, indent=2)

    try:
        tables = conn.execute(
            "SELECT name, sql FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
        for row in tables:
            name = str(row["name"])
            # SQLite cannot parameterise a table name. The name comes from
            # sqlite_master rather than from anything a user typed, and is checked
            # against a plain-identifier pattern before it is interpolated.
            if not _IDENTIFIER.match(name):
                continue
            try:
                count = conn.execute(
                    f'SELECT COUNT(*) AS n FROM "{name}"'  # noqa: S608
                ).fetchone()
            except Exception:
                count = None
            payload["tables"][name] = {
                "schema": row["sql"],
                "rows": int(count["n"]) if count else None,
            }
    finally:
        conn.close()
    return json.dumps(payload, indent=2)


def _recent_disc_reports() -> str:
    from flashgames.core.db import connect

    database = paths().database
    if not database.exists():
        return "[]"
    try:
        conn = connect(database, read_only=True)
    except Exception:
        return "[]"
    try:
        rows = conn.execute(
            "SELECT scan_json FROM discs ORDER BY scanned_at DESC LIMIT ?",
            (MAX_DISC_REPORTS,),
        ).fetchall()
    except Exception:
        return "[]"
    finally:
        conn.close()

    reports = []
    for row in rows:
        try:
            reports.append(json.loads(row["scan_json"]))
        except (ValueError, TypeError):
            continue
    return json.dumps(reports, indent=2)


def build_bundle_contents() -> dict[str, str]:
    """Every file that goes into the zip, already redacted."""
    generated = dt.datetime.now(tz=dt.UTC).replace(microsecond=0).isoformat()
    contents = {
        "README.txt": (
            "FlashGames diagnostics\n"
            f"Generated: {generated}\n"
            f"Version: {__version__}\n\n"
            "This file contains a report about this computer, recent log entries, "
            "and the structure of the games database. Your username has been "
            "replaced with USER. It contains no personal files and no game data.\n"
        ),
        "system-report.json": _safe(_system_report_json),
        "flashgames.log": _safe(_log_tail),
        "database-schema.json": _safe(_database_summary),
        "recent-discs.json": _safe(_recent_disc_reports),
    }
    return {name: redact(text) for name, text in contents.items()}


def _safe(producer: Any) -> str:
    """A section that fails must not take the whole bundle down with it."""
    try:
        return str(producer())
    except Exception as exc:
        log.exception("support bundle section failed")
        return f"(could not be collected: {type(exc).__name__}: {exc})"


def write_support_bundle(destination: Path | None = None) -> Path:
    """Write the bundle and return where it landed."""
    stamp = dt.datetime.now(tz=dt.UTC).strftime("%Y%m%d-%H%M%S")
    target = destination or (Path.home() / f"flashgames-diagnostics-{stamp}.zip")
    target.parent.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in build_bundle_contents().items():
            archive.writestr(name, text)

    log.info("wrote support bundle to %s", target)
    return target
