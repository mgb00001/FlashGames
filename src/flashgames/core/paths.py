"""XDG path resolution.

Every path the app writes to goes through here, so tests can redirect the whole
tree at a ``tmp_path`` by setting the XDG environment variables. Nothing is
created until :func:`ensure_dirs` is called.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

APP_ID = "org.flashgames.App"
APP_NAME = "flashgames"

__all__ = ["APP_ID", "APP_NAME", "Paths", "paths"]


def _xdg(var: str, default: str) -> Path:
    raw = os.environ.get(var, "").strip()
    base = Path(raw) if raw else Path.home() / default
    return base


@dataclass(frozen=True, slots=True)
class Paths:
    """Resolved locations for config, data, cache and generated launchers."""

    config_home: Path
    data_home: Path
    cache_home: Path
    state_home: Path

    @classmethod
    def from_env(cls) -> Paths:
        return cls(
            config_home=_xdg("XDG_CONFIG_HOME", ".config"),
            data_home=_xdg("XDG_DATA_HOME", ".local/share"),
            cache_home=_xdg("XDG_CACHE_HOME", ".cache"),
            state_home=_xdg("XDG_STATE_HOME", ".local/state"),
        )

    # -- files ------------------------------------------------------------- #

    @property
    def config_file(self) -> Path:
        return self.config_home / APP_NAME / "config.toml"

    @property
    def database(self) -> Path:
        return self.data_home / APP_NAME / "library.db"

    @property
    def log_file(self) -> Path:
        return self.logs / "flashgames.log"

    # -- directories ------------------------------------------------------- #

    @property
    def data_dir(self) -> Path:
        return self.data_home / APP_NAME

    @property
    def prefixes(self) -> Path:
        return self.data_dir / "prefixes"

    @property
    def isos(self) -> Path:
        return self.data_dir / "isos"

    @property
    def logs(self) -> Path:
        return self.data_dir / "logs"

    @property
    def covers(self) -> Path:
        return self.data_dir / "covers"

    @property
    def cache_dir(self) -> Path:
        return self.cache_home / APP_NAME

    @property
    def titledb_cache(self) -> Path:
        return self.cache_dir / "titles.json"

    @property
    def applications(self) -> Path:
        """Where generated .desktop launchers go."""
        return self.data_home / "applications"

    def prefix_for(self, slug: str) -> Path:
        return self.prefixes / slug

    def ensure_dirs(self) -> None:
        """Create every directory the app writes to. Safe to call repeatedly."""
        for path in (
            self.config_home / APP_NAME,
            self.data_dir,
            self.prefixes,
            self.isos,
            self.logs,
            self.covers,
            self.cache_dir,
            self.applications,
        ):
            path.mkdir(parents=True, exist_ok=True)


def paths() -> Paths:
    """Resolve paths from the current environment.

    Deliberately not cached: tests patch the XDG variables between cases.
    """
    return Paths.from_env()
