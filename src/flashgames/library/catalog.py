"""Games CRUD over the SQLite schema in :mod:`flashgames.core.db`.

The catalogue is the app's memory: what has been scanned, what installed where, and
what happened when it was last launched. Everything the Shelf renders comes from
here, and every write goes through one transaction so an interrupted install cannot
leave a half-registered game behind.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from flashgames.core.db import fetch_all, fetch_one, transaction
from flashgames.core.log import get_logger
from flashgames.core.models import (
    DiscReport,
    Playability,
    WindowsVersion,
    WineArch,
    to_builtin,
)

__all__ = ["Catalog", "GameRecord", "slugify"]

log = get_logger(__name__)

_SLUG_STRIP = re.compile(r"[^a-z0-9]+")


def slugify(name: str) -> str:
    """A filesystem- and URL-safe identifier for a title.

    Used for the prefix directory and the ``.desktop`` filename, so it must be
    stable: renaming a game must not orphan its prefix.
    """
    slug = _SLUG_STRIP.sub("-", name.strip().lower()).strip("-")
    return slug or "game"


def _now() -> str:
    return dt.datetime.now(tz=dt.UTC).replace(microsecond=0).isoformat()


@dataclass(frozen=True, slots=True)
class GameRecord:
    """One row of ``games``, in the vocabulary the rest of the app speaks."""

    id: int
    slug: str
    title: str
    fingerprint: str | None = None
    volume_label: str | None = None
    prefix_path: str | None = None
    wine_arch: WineArch = WineArch.WIN32
    windows_version: WindowsVersion | None = None
    install_dir_win: str | None = None
    exe_path_win: str | None = None
    playability: Playability = Playability.UNKNOWN
    drm_scheme: str | None = None
    cover_path: str | None = None
    title_id: str | None = None
    created_at: str | None = None
    last_played_at: str | None = None
    play_count: int = 0

    @property
    def is_playable(self) -> bool:
        """Whether a PLAY button should do anything."""
        return self.exe_path_win is not None and self.prefix_path is not None

    @property
    def badge(self) -> str:
        """The Shelf tile's status badge (plan section 5.3)."""
        if self.playability is Playability.RED:
            return "blocked"
        if not self.is_playable:
            return "not-installed"
        if self.playability is Playability.AMBER:
            return "needs-a-fix"
        if self.playability is Playability.UNKNOWN:
            return "untested"
        return "ready"

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> GameRecord:
        return cls(
            id=int(row["id"]),
            slug=str(row["slug"]),
            title=str(row["title"]),
            fingerprint=row["fingerprint"],
            volume_label=row["volume_label"],
            prefix_path=row["prefix_path"],
            wine_arch=_enum(WineArch, row["wine_arch"], WineArch.WIN32),
            windows_version=_optional_enum(WindowsVersion, row["windows_version"]),
            install_dir_win=row["install_dir_win"],
            exe_path_win=row["exe_path_win"],
            playability=_enum(Playability, row["playability"], Playability.UNKNOWN),
            drm_scheme=row["drm_scheme"],
            cover_path=row["cover_path"],
            title_id=row["title_id"],
            created_at=row["created_at"],
            last_played_at=row["last_played_at"],
            play_count=int(row["play_count"] or 0),
        )


def _enum[T](enum_type: type[T], value: Any, default: T) -> T:
    try:
        return enum_type(value)  # type: ignore[call-arg]
    except (ValueError, TypeError):
        return default


def _optional_enum[T](enum_type: type[T], value: Any) -> T | None:
    if value is None:
        return None
    try:
        return enum_type(value)  # type: ignore[call-arg]
    except (ValueError, TypeError):
        return None


class Catalog:
    """Everything the app stores about games and the discs they came from."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    # -- games ------------------------------------------------------------- #

    def list_games(self) -> list[GameRecord]:
        rows = fetch_all(self.conn, "SELECT * FROM games ORDER BY title COLLATE NOCASE")
        return [GameRecord.from_row(row) for row in rows]

    def by_slug(self, slug: str) -> GameRecord | None:
        row = fetch_one(self.conn, "SELECT * FROM games WHERE slug = ?", (slug,))
        return GameRecord.from_row(row) if row else None

    def by_id(self, game_id: int) -> GameRecord | None:
        row = fetch_one(self.conn, "SELECT * FROM games WHERE id = ?", (game_id,))
        return GameRecord.from_row(row) if row else None

    def by_fingerprint(self, fingerprint: str) -> GameRecord | None:
        """Find a game by a disc fingerprint, including its non-primary discs."""
        row = fetch_one(
            self.conn,
            """
            SELECT g.* FROM games g
            WHERE g.fingerprint = ?
            UNION
            SELECT g.* FROM games g
            JOIN discs d ON d.game_id = g.id
            WHERE d.fingerprint = ?
            LIMIT 1
            """,
            (fingerprint, fingerprint),
        )
        return GameRecord.from_row(row) if row else None

    def by_volume_label(self, label: str) -> GameRecord | None:
        row = fetch_one(
            self.conn,
            "SELECT * FROM games WHERE volume_label = ? COLLATE NOCASE LIMIT 1",
            (label,),
        )
        return GameRecord.from_row(row) if row else None

    def upsert_game(
        self,
        *,
        slug: str,
        title: str,
        fingerprint: str | None = None,
        volume_label: str | None = None,
        prefix_path: Path | str | None = None,
        wine_arch: WineArch = WineArch.WIN32,
        windows_version: WindowsVersion | None = None,
        install_dir_win: str | None = None,
        exe_path_win: str | None = None,
        playability: Playability = Playability.UNKNOWN,
        drm_scheme: str | None = None,
        cover_path: Path | str | None = None,
        title_id: str | None = None,
    ) -> GameRecord:
        """Create or update a game by slug, leaving unspecified fields alone.

        Update rather than replace: re-scanning a disc must not wipe the install
        directory recorded when the game was set up.
        """
        existing = self.by_slug(slug)
        with transaction(self.conn):
            if existing is None:
                self.conn.execute(
                    """
                    INSERT INTO games (
                      slug, title, fingerprint, volume_label, prefix_path, wine_arch,
                      windows_version, install_dir_win, exe_path_win, playability,
                      drm_scheme, cover_path, title_id, created_at, play_count
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,0)
                    """,
                    (
                        slug,
                        title,
                        fingerprint,
                        volume_label,
                        str(prefix_path) if prefix_path else None,
                        str(wine_arch.value),
                        windows_version.value if windows_version else None,
                        install_dir_win,
                        exe_path_win,
                        str(playability.value),
                        drm_scheme,
                        str(cover_path) if cover_path else None,
                        title_id,
                        _now(),
                    ),
                )
            else:
                self.conn.execute(
                    """
                    UPDATE games SET
                      title = ?,
                      fingerprint = COALESCE(?, fingerprint),
                      volume_label = COALESCE(?, volume_label),
                      prefix_path = COALESCE(?, prefix_path),
                      wine_arch = ?,
                      windows_version = COALESCE(?, windows_version),
                      install_dir_win = COALESCE(?, install_dir_win),
                      exe_path_win = COALESCE(?, exe_path_win),
                      playability = ?,
                      drm_scheme = COALESCE(?, drm_scheme),
                      cover_path = COALESCE(?, cover_path),
                      title_id = COALESCE(?, title_id)
                    WHERE slug = ?
                    """,
                    (
                        title,
                        fingerprint,
                        volume_label,
                        str(prefix_path) if prefix_path else None,
                        str(wine_arch.value),
                        windows_version.value if windows_version else None,
                        install_dir_win,
                        exe_path_win,
                        str(playability.value),
                        drm_scheme,
                        str(cover_path) if cover_path else None,
                        title_id,
                        slug,
                    ),
                )
        record = self.by_slug(slug)
        assert record is not None
        return record

    def delete_game(self, slug: str) -> bool:
        """Forget a game. Cascades to its discs and findings."""
        with transaction(self.conn):
            cursor = self.conn.execute("DELETE FROM games WHERE slug = ?", (slug,))
        return cursor.rowcount > 0

    def set_install_location(
        self, slug: str, *, install_dir_win: str, exe_path_win: str
    ) -> None:
        with transaction(self.conn):
            self.conn.execute(
                "UPDATE games SET install_dir_win = ?, exe_path_win = ? WHERE slug = ?",
                (install_dir_win, exe_path_win, slug),
            )

    def record_launch(self, slug: str) -> None:
        """Bump the play count and remember when, for the Shelf's sort orders."""
        with transaction(self.conn):
            self.conn.execute(
                """
                UPDATE games
                SET play_count = play_count + 1, last_played_at = ?
                WHERE slug = ?
                """,
                (_now(), slug),
            )
        game = self.by_slug(slug)
        if game is not None:
            self.record_event(game.id, "launch", {})

    # -- discs -------------------------------------------------------------- #

    def record_disc(
        self,
        report: DiscReport,
        *,
        game_id: int | None = None,
        disc_number: int | None = None,
    ) -> int:
        """Store a scan and its findings. Returns the disc row id.

        Re-scanning the same disc updates the existing row rather than piling up
        duplicates, so the Disc Doctor can be run repeatedly without cost.
        """
        scan = report.scan
        payload = json.dumps(to_builtin(report), separators=(",", ":"))
        existing = fetch_one(
            self.conn,
            "SELECT id FROM discs WHERE fingerprint = ?",
            (scan.fingerprint,),
        )

        with transaction(self.conn):
            if existing is None:
                cursor = self.conn.execute(
                    """
                    INSERT INTO discs (
                      game_id, disc_number, fingerprint, volume_label,
                      scanned_at, scan_json
                    ) VALUES (?,?,?,?,?,?)
                    """,
                    (
                        game_id,
                        disc_number,
                        scan.fingerprint,
                        scan.volume_label,
                        _now(),
                        payload,
                    ),
                )
                disc_id = int(cursor.lastrowid or 0)
            else:
                disc_id = int(existing["id"])
                self.conn.execute(
                    """
                    UPDATE discs SET
                      game_id = COALESCE(?, game_id),
                      disc_number = COALESCE(?, disc_number),
                      volume_label = ?, scanned_at = ?, scan_json = ?
                    WHERE id = ?
                    """,
                    (
                        game_id,
                        disc_number,
                        scan.volume_label,
                        _now(),
                        payload,
                        disc_id,
                    ),
                )
                self.conn.execute("DELETE FROM findings WHERE disc_id = ?", (disc_id,))

            for finding in report.findings:
                self.conn.execute(
                    """
                    INSERT INTO findings (disc_id, scheme, confidence, evidence_json)
                    VALUES (?,?,?,?)
                    """,
                    (
                        disc_id,
                        finding.scheme,
                        finding.confidence,
                        json.dumps(list(finding.evidence)),
                    ),
                )
        return disc_id

    def discs_for(self, game_id: int) -> list[sqlite3.Row]:
        return fetch_all(
            self.conn,
            "SELECT * FROM discs WHERE game_id = ? ORDER BY disc_number, id",
            (game_id,),
        )

    def last_report_for(self, fingerprint: str) -> dict[str, Any] | None:
        """The stored DiscReport for a fingerprint, if we have scanned it before."""
        row = fetch_one(
            self.conn,
            "SELECT scan_json FROM discs WHERE fingerprint = ?",
            (fingerprint,),
        )
        if row is None or not row["scan_json"]:
            return None
        try:
            payload = json.loads(row["scan_json"])
        except ValueError:
            return None
        return payload if isinstance(payload, dict) else None

    # -- images -------------------------------------------------------------- #

    def record_image(
        self,
        *,
        path: Path | str,
        sha256: str | None,
        size_bytes: int,
        rip_errors: int = 0,
        map_path: Path | str | None = None,
        game_id: int | None = None,
    ) -> int:
        with transaction(self.conn):
            cursor = self.conn.execute(
                """
                INSERT INTO images (
                  game_id, path, sha256, size_bytes, rip_errors,
                  ddrescue_map_path, created_at
                ) VALUES (?,?,?,?,?,?,?)
                """,
                (
                    game_id,
                    str(path),
                    sha256,
                    size_bytes,
                    rip_errors,
                    str(map_path) if map_path else None,
                    _now(),
                ),
            )
        return int(cursor.lastrowid or 0)

    def list_images(self, game_id: int | None = None) -> list[sqlite3.Row]:
        if game_id is None:
            return fetch_all(self.conn, "SELECT * FROM images ORDER BY created_at DESC")
        return fetch_all(
            self.conn,
            "SELECT * FROM images WHERE game_id = ? ORDER BY created_at DESC",
            (game_id,),
        )

    def image_for_path(self, path: Path | str) -> sqlite3.Row | None:
        return fetch_one(self.conn, "SELECT * FROM images WHERE path = ?", (str(path),))

    # -- events -------------------------------------------------------------- #

    def record_event(
        self, game_id: int | None, kind: str, detail: dict[str, Any]
    ) -> None:
        with transaction(self.conn):
            self.conn.execute(
                "INSERT INTO events (game_id, kind, at, detail_json) VALUES (?,?,?,?)",
                (game_id, kind, _now(), json.dumps(detail, separators=(",", ":"))),
            )

    def recent_events(self, limit: int = 50) -> list[sqlite3.Row]:
        return fetch_all(
            self.conn,
            "SELECT * FROM events ORDER BY at DESC, id DESC LIMIT ?",
            (limit,),
        )

    # -- convenience ---------------------------------------------------------- #

    def register_from_report(
        self,
        report: DiscReport,
        *,
        slug: str | None = None,
        prefix_path: Path | str | None = None,
    ) -> GameRecord:
        """Add or update a game straight from a Disc Doctor report.

        The name falls back through title database → volume label → "Unknown disc",
        so a disc we cannot identify still gets a shelf entry the user can rename
        rather than vanishing.
        """
        name = report.title_name or report.scan.volume_label or "Unknown disc"
        identifier = slug or slugify(report.title_id or name)
        game = self.upsert_game(
            slug=identifier,
            title=name,
            fingerprint=report.scan.fingerprint,
            volume_label=report.scan.volume_label,
            prefix_path=prefix_path,
            wine_arch=report.wine_arch,
            windows_version=report.windows_version,
            playability=report.playability,
            drm_scheme=report.drm_scheme,
            title_id=report.title_id,
        )
        self.record_disc(report, game_id=game.id)
        return game

    def games_needing_attention(self) -> list[GameRecord]:
        """For the Shelf's "needs attention" filter."""
        return [g for g in self.list_games() if g.badge in ("needs-a-fix", "blocked")]


def summarise(games: Sequence[GameRecord] | Iterable[GameRecord]) -> str:
    """One line for the empty/populated state of the Shelf."""
    items = list(games)
    if not items:
        return "No games yet. Pop a disc in and FlashGames will take a look."
    ready = sum(1 for g in items if g.badge == "ready")
    if ready == len(items):
        return f"{len(items)} games, all ready to play."
    return f"{len(items)} games, {ready} ready to play."
