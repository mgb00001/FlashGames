"""SQLite schema and migrations for the game library.

Schema changes are append-only: add a new entry to :data:`MIGRATIONS`, never edit
an existing one. ``schema_version`` holds the highest applied version.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

from flashgames.core.log import get_logger

__all__ = ["MIGRATIONS", "SCHEMA_VERSION", "connect", "migrate", "transaction"]

log = get_logger(__name__)

_V1 = """
CREATE TABLE IF NOT EXISTS games (
  id INTEGER PRIMARY KEY,
  slug TEXT UNIQUE NOT NULL,
  title TEXT NOT NULL,
  fingerprint TEXT,
  volume_label TEXT,
  prefix_path TEXT,
  wine_arch TEXT,
  windows_version TEXT,
  install_dir_win TEXT,
  exe_path_win TEXT,
  playability TEXT,
  drm_scheme TEXT,
  cover_path TEXT,
  title_id TEXT,
  created_at TEXT,
  last_played_at TEXT,
  play_count INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS discs (
  id INTEGER PRIMARY KEY,
  game_id INTEGER REFERENCES games(id) ON DELETE CASCADE,
  disc_number INTEGER,
  fingerprint TEXT,
  volume_label TEXT,
  scanned_at TEXT,
  scan_json TEXT
);

CREATE TABLE IF NOT EXISTS images (
  id INTEGER PRIMARY KEY,
  game_id INTEGER REFERENCES games(id) ON DELETE SET NULL,
  path TEXT NOT NULL,
  sha256 TEXT,
  size_bytes INTEGER,
  rip_errors INTEGER NOT NULL DEFAULT 0,
  ddrescue_map_path TEXT,
  created_at TEXT
);

CREATE TABLE IF NOT EXISTS findings (
  id INTEGER PRIMARY KEY,
  disc_id INTEGER REFERENCES discs(id) ON DELETE CASCADE,
  scheme TEXT NOT NULL,
  confidence REAL NOT NULL,
  evidence_json TEXT
);

CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY,
  game_id INTEGER,
  kind TEXT NOT NULL,
  at TEXT NOT NULL,
  detail_json TEXT
);

CREATE INDEX IF NOT EXISTS idx_discs_fingerprint ON discs(fingerprint);
CREATE INDEX IF NOT EXISTS idx_games_fingerprint ON games(fingerprint);
CREATE INDEX IF NOT EXISTS idx_events_game ON events(game_id, at);
"""

# (version, description, sql). Append only.
MIGRATIONS: tuple[tuple[int, str, str], ...] = ((1, "initial schema", _V1),)

SCHEMA_VERSION = MIGRATIONS[-1][0]


def connect(path: Path | str, *, read_only: bool = False) -> sqlite3.Connection:
    """Open the library database with the pragmas we rely on.

    Passing ``":memory:"`` is supported and used by the tests.
    """
    target = str(path)
    if target != ":memory:":
        Path(target).parent.mkdir(parents=True, exist_ok=True)
    if read_only and target != ":memory:":
        conn = sqlite3.connect(
            f"file:{Path(target).as_posix()}?mode=ro", uri=True, timeout=10
        )
    else:
        conn = sqlite3.connect(target, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    if not read_only:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
    return conn


def _current_version(conn: sqlite3.Connection) -> int:
    conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
    row = conn.execute("SELECT MAX(version) AS v FROM schema_version").fetchone()
    return int(row["v"]) if row is not None and row["v"] is not None else 0


def statements(script: str) -> Iterator[str]:
    """Split a SQL script into individual statements.

    ``executescript`` cannot be used inside a transaction: it issues an implicit
    COMMIT first, which silently discards the BEGIN we opened and makes the
    migration non-atomic. Splitting via :func:`sqlite3.complete_statement` — which
    understands quoted semicolons — lets each migration apply as one transaction.
    """
    buffer = ""
    for line in script.splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            statement = buffer.strip()
            if statement:
                yield statement
            buffer = ""
    remainder = buffer.strip()
    if remainder:
        yield remainder


def migrate(conn: sqlite3.Connection) -> int:
    """Apply pending migrations atomically. Returns the resulting schema version."""
    version = _current_version(conn)
    for target, description, sql in MIGRATIONS:
        if target <= version:
            continue
        log.info("applying migration %d (%s)", target, description)
        with transaction(conn):
            for statement in statements(sql):
                conn.execute(statement)
            conn.execute("INSERT INTO schema_version (version) VALUES (?)", (target,))
        version = target
    return version


def open_library(path: Path | str) -> sqlite3.Connection:
    """Connect and bring the schema up to date in one call."""
    conn = connect(path)
    migrate(conn)
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Explicit transaction; ``isolation_level=None`` means we drive it ourselves."""
    conn.execute("BEGIN")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def fetch_all(
    conn: sqlite3.Connection, sql: str, params: Any = ()
) -> list[sqlite3.Row]:
    with closing(conn.execute(sql, params)) as cursor:
        return cursor.fetchall()


def fetch_one(
    conn: sqlite3.Connection, sql: str, params: Any = ()
) -> sqlite3.Row | None:
    with closing(conn.execute(sql, params)) as cursor:
        row: sqlite3.Row | None = cursor.fetchone()
        return row
