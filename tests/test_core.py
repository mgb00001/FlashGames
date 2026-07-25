"""Core layer: models, paths, logging, database, subprocess plumbing."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import sys
from pathlib import Path

import pytest

from flashgames.core import db
from flashgames.core.log import redact, setup_logging
from flashgames.core.models import (
    CheckResult,
    Playability,
    Status,
    SystemReport,
    Verdict,
    to_builtin,
)
from flashgames.core.paths import Paths
from flashgames.core.runner import CommandError, ProgressEvent, arun, iter_ndjson, run

# --------------------------------------------------------------------------- #
# Models
# --------------------------------------------------------------------------- #


def _check(key: str, status: Status, *, blocks: bool = False) -> CheckResult:
    return CheckResult(
        key=key,
        label=key.title(),
        status=status,
        detail="detail",
        blocks_install=blocks,
    )


def test_status_severity_ordering() -> None:
    assert Status.worst([Status.PASS, Status.WARN]) is Status.WARN
    assert Status.worst([Status.WARN, Status.FAIL]) is Status.FAIL
    assert Status.worst([Status.PASS, Status.UNKNOWN]) is Status.UNKNOWN
    assert Status.worst([]) is Status.PASS


def test_a_blocking_check_must_be_a_failure() -> None:
    with pytest.raises(ValueError, match="blocks install"):
        CheckResult(
            key="x", label="X", status=Status.WARN, detail="", blocks_install=True
        )


def test_verdict_is_ready_when_everything_passes() -> None:
    report = SystemReport.from_checks(
        [_check("a", Status.PASS), _check("b", Status.PASS)],
        generated_at="2026-07-25T00:00:00+00:00",
        app_version="0.1.0",
    )

    assert report.verdict is Verdict.READY
    assert report.warnings == ()


def test_verdict_warns_on_any_non_pass() -> None:
    report = SystemReport.from_checks(
        [_check("a", Status.PASS), _check("b", Status.WARN)],
        generated_at="t",
        app_version="0.1.0",
    )

    assert report.verdict is Verdict.READY_WITH_WARNINGS
    assert len(report.warnings) == 1


def test_verdict_is_blocked_by_a_blocking_check() -> None:
    report = SystemReport.from_checks(
        [_check("a", Status.WARN), _check("b", Status.FAIL, blocks=True)],
        generated_at="t",
        app_version="0.1.0",
    )

    assert report.verdict is Verdict.BLOCKED
    assert [c.key for c in report.blockers] == ["b"]


def test_report_lookup_by_key() -> None:
    report = SystemReport.from_checks(
        [_check("ram", Status.PASS)], generated_at="t", app_version="0.1.0"
    )

    assert report.check("ram") is not None
    assert report.check("absent") is None


def test_every_verdict_has_a_headline() -> None:
    for verdict in Verdict:
        assert verdict.headline


def test_every_playability_has_a_plain_english_summary() -> None:
    for playability in Playability:
        assert playability.summary
    # The machine token, not the prose, is what the database column stores.
    assert Playability.GREEN.value == "green"
    assert Playability.GREEN.summary == "should just work"


def test_to_builtin_round_trips_through_json() -> None:
    report = SystemReport.from_checks(
        [_check("ram", Status.WARN)], generated_at="t", app_version="0.1.0"
    )

    payload = json.loads(report.to_json())

    assert payload["checks"][0]["status"] == "warn"
    assert payload["verdict"] == "ready_with_warnings"


def test_to_builtin_handles_sets_and_nested_tuples() -> None:
    assert to_builtin({"a": (1, 2), "b": frozenset({3})}) == {"a": [1, 2], "b": [3]}


def test_finding_confidence_must_be_a_probability() -> None:
    from flashgames.core.models import Finding

    with pytest.raises(ValueError, match="out of range"):
        Finding(scheme="safedisc", confidence=1.5)


# --------------------------------------------------------------------------- #
# Paths
# --------------------------------------------------------------------------- #


def test_paths_follow_the_xdg_variables(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))

    paths = Paths.from_env()

    assert paths.database == tmp_path / "data/flashgames/library.db"
    assert paths.config_file == tmp_path / "config/flashgames/config.toml"
    assert paths.prefix_for("jazz-jackrabbit-2").name == "jazz-jackrabbit-2"
    assert paths.applications == tmp_path / "data/applications"
    assert paths.titledb_cache == tmp_path / "cache/flashgames/titles.json"


def test_ensure_dirs_is_idempotent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    paths = Paths.from_env()

    paths.ensure_dirs()
    paths.ensure_dirs()

    assert paths.prefixes.is_dir()
    assert paths.isos.is_dir()
    assert paths.logs.is_dir()


# --------------------------------------------------------------------------- #
# Logging
# --------------------------------------------------------------------------- #


def test_home_directory_is_redacted() -> None:
    text = f"opening {Path.home()}/.local/share/flashgames/library.db"

    assert str(Path.home()) not in redact(text)
    assert "~" in redact(text)


def test_logging_setup_is_idempotent_and_writes_a_file() -> None:
    import logging

    setup_logging()
    setup_logging()
    logger = logging.getLogger("flashgames.test")
    logger.warning("hello from %s", "the test")

    from flashgames.core.paths import paths

    assert paths().log_file.exists()
    assert "hello from the test" in paths().log_file.read_text(encoding="utf-8")


# --------------------------------------------------------------------------- #
# Database
# --------------------------------------------------------------------------- #


def test_migrations_create_every_table() -> None:
    conn = db.connect(":memory:")
    version = db.migrate(conn)

    tables = {
        row["name"]
        for row in db.fetch_all(
            conn, "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }

    assert version == db.SCHEMA_VERSION
    assert {
        "games",
        "discs",
        "images",
        "findings",
        "events",
        "schema_version",
    } <= tables


def test_migrations_are_idempotent() -> None:
    conn = db.connect(":memory:")

    assert db.migrate(conn) == db.migrate(conn) == db.SCHEMA_VERSION


def test_open_library_creates_the_file(tmp_path: Path) -> None:
    target = tmp_path / "nested" / "library.db"

    conn = db.open_library(target)
    conn.close()

    assert target.exists()


def test_a_failing_transaction_rolls_back() -> None:
    conn = db.open_library(":memory:")
    conn.execute("INSERT INTO games (slug, title) VALUES ('a', 'A')")

    with pytest.raises(RuntimeError), db.transaction(conn):
        conn.execute("INSERT INTO games (slug, title) VALUES ('b', 'B')")
        raise RuntimeError("boom")

    slugs = {row["slug"] for row in db.fetch_all(conn, "SELECT slug FROM games")}
    assert slugs == {"a"}


def test_slug_is_unique() -> None:
    conn = db.open_library(":memory:")
    conn.execute("INSERT INTO games (slug, title) VALUES ('a', 'A')")

    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO games (slug, title) VALUES ('a', 'Again')")


def test_deleting_a_game_cascades_to_its_discs() -> None:
    conn = db.open_library(":memory:")
    conn.execute("INSERT INTO games (id, slug, title) VALUES (1, 'a', 'A')")
    conn.execute("INSERT INTO discs (game_id, disc_number) VALUES (1, 1)")

    conn.execute("DELETE FROM games WHERE id = 1")

    assert db.fetch_all(conn, "SELECT id FROM discs") == []


# --------------------------------------------------------------------------- #
# Runner
# --------------------------------------------------------------------------- #


def test_run_captures_stdout() -> None:
    result = run([sys.executable, "-c", "print('hello')"])

    assert result.ok
    assert result.stdout.strip() == "hello"
    assert result.returncode == 0


def test_run_reports_a_nonzero_exit_without_raising() -> None:
    result = run([sys.executable, "-c", "import sys; sys.exit(3)"])

    assert not result.ok
    assert result.returncode == 3


def test_check_raises_on_failure() -> None:
    result = run([sys.executable, "-c", "import sys; sys.exit(1)"])

    with pytest.raises(CommandError):
        result.check()


def test_a_missing_command_is_not_found() -> None:
    result = run(["definitely-not-a-real-command-xyz"])

    assert result.not_found
    assert result.returncode == 127


def test_run_times_out() -> None:
    result = run([sys.executable, "-c", "import time; time.sleep(5)"], timeout=0.5)

    assert result.timed_out
    assert result.returncode == 124


def test_json_output_is_parsed() -> None:
    result = run([sys.executable, "-c", "print('{\"a\": 1}')"])

    assert result.json() == {"a": 1}


def test_non_json_output_returns_none() -> None:
    assert run([sys.executable, "-c", "print('nope')"]).json() is None


def test_output_falls_back_to_stderr() -> None:
    result = run([sys.executable, "-c", "import sys; print('warn', file=sys.stderr)"])

    assert result.output.strip() == "warn"


async def test_arun_streams_lines() -> None:
    lines: list[str] = []
    result = await arun(
        [sys.executable, "-c", "print('one'); print('two')"], on_stdout=lines.append
    )

    assert result.ok
    assert lines == ["one", "two"]


async def test_arun_splits_carriage_returns() -> None:
    """ddrescue overwrites its status line with \\r and never emits a newline."""
    lines: list[str] = []
    await arun(
        [sys.executable, "-c", r"import sys; sys.stdout.write('a\rb\rc')"],
        on_stdout=lines.append,
    )

    assert lines == ["a", "b", "c"]


async def test_arun_accepts_an_async_sink() -> None:
    lines: list[str] = []

    async def sink(line: str) -> None:
        await asyncio.sleep(0)
        lines.append(line)

    await arun([sys.executable, "-c", "print('async')"], on_stdout=sink)

    assert lines == ["async"]


async def test_arun_terminates_on_timeout() -> None:
    result = await arun(
        [sys.executable, "-c", "import time; time.sleep(10)"], timeout=0.5
    )

    assert result.timed_out
    assert result.returncode == 124


async def test_arun_reports_a_missing_command() -> None:
    result = await arun(["definitely-not-a-real-command-xyz"])

    assert result.not_found


# --------------------------------------------------------------------------- #
# Progress protocol
# --------------------------------------------------------------------------- #


def test_progress_event_round_trips() -> None:
    original = ProgressEvent(
        step="install_wine", state="running", pct=42, message="Unpacking wine-stable…"
    )

    parsed = ProgressEvent.parse(original.to_line())

    assert parsed == original


def test_progress_event_parses_the_documented_shapes() -> None:
    done = ProgressEvent.parse(
        '{"step":"install_wine","state":"done","pct":100,"duration_s":91.4}'
    )
    failed = ProgressEvent.parse(
        '{"step":"install_wine","state":"failed",'
        '"error":"E: Unable to locate package","hint":"check the repo"}'
    )

    assert done is not None
    assert done.finished
    assert done.duration_s == 91.4
    assert failed is not None
    assert failed.state == "failed"
    assert failed.hint == "check the repo"


def test_progress_event_ignores_noise() -> None:
    assert ProgressEvent.parse("Reading package lists...") is None
    assert ProgressEvent.parse("{not json") is None
    assert ProgressEvent.parse('{"no_step": true}') is None


def test_iter_ndjson_skips_interleaved_output() -> None:
    lines = [
        "Reading package lists...",
        '{"step":"apt_update","state":"running","pct":10}',
        "Get:1 http://archive.ubuntu.com",
        '{"step":"apt_update","state":"done","pct":100}',
    ]

    events = list(iter_ndjson(lines))

    assert [e.state for e in events] == ["running", "done"]
