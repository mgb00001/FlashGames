"""Load, merge and match against the title database.

Matching runs strongest-first: an exact ``fg1:`` fingerprint, then the ISO9660
volume label, then a distinctive file path, then a fuzzy name comparison. Each
result carries how it was matched so the UI can be honest about its confidence.
"""

from __future__ import annotations

import difflib
import json
import re
from collections import Counter
from dataclasses import dataclass, field, replace
from enum import StrEnum
from importlib import resources
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

from flashgames.core.log import get_logger
from flashgames.core.models import DiscScan, WindowsVersion, WineArch
from flashgames.titledb.schema import ValidationError, validate_titles

__all__ = [
    "FUZZY_THRESHOLD",
    "MatchKind",
    "Patch",
    "Title",
    "TitleDatabase",
    "TitleMatch",
    "WineSettings",
    "load_bundled",
    "load_path",
    "search_urls",
]

log = get_logger(__name__)

BUNDLED_RESOURCE = "titles.json"

#: Minimum similarity for a fuzzy name match to count.
FUZZY_THRESHOLD = 0.82


class MatchKind(StrEnum):
    FINGERPRINT = "fingerprint"
    VOLUME_LABEL = "volume_label"
    FILES = "files"
    FUZZY_NAME = "fuzzy_name"

    @property
    def is_exact(self) -> bool:
        return self in (MatchKind.FINGERPRINT, MatchKind.FILES)


@dataclass(frozen=True, slots=True)
class Patch:
    """A download offered to the user. Only ever official or community docs."""

    label: str
    url: str
    sha256: str
    patch_source: str
    kind: str = "official"

    @property
    def is_official(self) -> bool:
        return self.patch_source == "official"


@dataclass(frozen=True, slots=True)
class WineSettings:
    """Per-title Wine configuration."""

    windows_version: WindowsVersion = WindowsVersion.XP
    arch: WineArch = WineArch.WIN32
    winetricks: tuple[str, ...] = ()
    dll_overrides: dict[str, str] = field(default_factory=dict)
    virtual_desktop: str | None = None
    appdb_url: str | None = None
    verdict: str = "untested"
    cpu_affinity: int | None = None
    mouse_warp_override: str | None = None

    @property
    def known_good(self) -> bool:
        """Platinum and gold ratings mean the title is known to work well."""
        return self.verdict in ("platinum", "gold")


@dataclass(frozen=True, slots=True)
class Title:
    """One entry in the compatibility database."""

    id: str
    name: str
    year: int | None = None
    publisher: str = ""
    verified: bool = False
    requires_base: str | None = None
    prefix_group: str | None = None
    fingerprints: tuple[str, ...] = ()
    volume_labels: tuple[str, ...] = ()
    files: tuple[str, ...] = ()
    drm_scheme: str | None = None
    drm_version: str | None = None
    drm_confirmed: bool = False
    wine: WineSettings = field(default_factory=WineSettings)
    patches: tuple[Patch, ...] = ()
    notes: str = ""

    @property
    def is_addon(self) -> bool:
        """Expansions and stuff packs install into the base game's prefix."""
        return self.requires_base is not None

    @property
    def official_patches(self) -> tuple[Patch, ...]:
        return tuple(p for p in self.patches if p.is_official)

    @property
    def display_name(self) -> str:
        return f"{self.name} ({self.year})" if self.year else self.name

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> Title:
        match = payload.get("match") or {}
        drm = payload.get("drm") or {}
        wine = payload.get("wine") or {}
        return cls(
            id=str(payload["id"]),
            name=str(payload["name"]),
            year=payload.get("year"),
            publisher=str(payload.get("publisher", "")),
            verified=bool(payload.get("verified", False)),
            requires_base=payload.get("requires_base"),
            prefix_group=payload.get("prefix_group"),
            fingerprints=tuple(match.get("fingerprints", ())),
            volume_labels=tuple(match.get("volume_labels", ())),
            files=tuple(match.get("files", ())),
            drm_scheme=drm.get("scheme"),
            drm_version=drm.get("version"),
            drm_confirmed=bool(drm.get("confirmed", False)),
            wine=WineSettings(
                windows_version=WindowsVersion(wine.get("windows_version", "xp")),
                arch=WineArch(wine.get("arch", "win32")),
                winetricks=tuple(wine.get("winetricks", ())),
                dll_overrides=dict(wine.get("dll_overrides", {})),
                virtual_desktop=wine.get("virtual_desktop"),
                appdb_url=wine.get("appdb_url"),
                verdict=str(wine.get("verdict", "untested")),
                cpu_affinity=wine.get("cpu_affinity"),
                mouse_warp_override=wine.get("mouse_warp_override"),
            ),
            patches=tuple(
                Patch(
                    label=str(p["label"]),
                    url=str(p["url"]),
                    sha256=str(p["sha256"]),
                    patch_source=str(p["patch_source"]),
                    kind=str(p.get("kind", "official")),
                )
                for p in payload.get("patches", ())
            ),
            notes=str(payload.get("notes", "")),
        )


@dataclass(frozen=True, slots=True)
class TitleMatch:
    """A title, plus how confident we are that it is the right one."""

    title: Title
    kind: MatchKind
    score: float

    @property
    def is_exact(self) -> bool:
        return self.kind.is_exact


def _normalise(text: str) -> str:
    """Fold a volume label or title name for comparison.

    ``SIMS2_EP1`` and ``The Sims 2 - University`` both reduce to word sequences we
    can compare without punctuation, articles or spacing getting in the way.
    """
    lowered = re.sub(r"[^a-z0-9]+", " ", text.lower())
    words = [w for w in lowered.split() if w not in ("the", "a", "an")]
    return " ".join(words)


@dataclass(frozen=True, slots=True)
class TitleDatabase:
    """An immutable, indexed view of ``titles.json``."""

    titles: tuple[Title, ...] = ()
    updated: str = ""

    def __post_init__(self) -> None:
        seen = Counter(t.id for t in self.titles)
        duplicates = sorted(title_id for title_id, count in seen.items() if count > 1)
        if duplicates:
            raise ValidationError(f"duplicate title ids: {duplicates}")

    def by_id(self, title_id: str) -> Title | None:
        return next((t for t in self.titles if t.id == title_id), None)

    def base_of(self, title: Title) -> Title | None:
        """The base game an add-on needs, if the database knows it."""
        return self.by_id(title.requires_base) if title.requires_base else None

    def prefix_group_for(self, title: Title) -> str:
        """Slug of the prefix this title installs into.

        Add-ons share the base game's prefix: a stuff pack installed into its own
        prefix would have nothing to attach to.
        """
        if title.prefix_group:
            return title.prefix_group
        base = self.base_of(title)
        if base is not None:
            return self.prefix_group_for(base)
        return title.id

    def merge(self, other: TitleDatabase) -> TitleDatabase:
        """Merge ``other`` over this database, by ``id``. Never executes anything."""
        merged: dict[str, Title] = {t.id: t for t in self.titles}
        for title in other.titles:
            merged[title.id] = title
        return TitleDatabase(
            titles=tuple(merged.values()),
            updated=other.updated or self.updated,
        )

    # -- matching ---------------------------------------------------------- #

    def match(self, scan: DiscScan) -> TitleMatch | None:
        """Best match for a scanned disc, or None."""
        for finder in (
            self._match_fingerprint,
            self._match_files,
            self._match_volume_label,
            self._match_fuzzy_name,
        ):
            found = finder(scan)
            if found is not None:
                log.info(
                    "disc matched %s by %s (score %.2f)",
                    found.title.id,
                    found.kind,
                    found.score,
                )
                return found
        return None

    def _match_fingerprint(self, scan: DiscScan) -> TitleMatch | None:
        for title in self.titles:
            if scan.fingerprint in title.fingerprints:
                return TitleMatch(title, MatchKind.FINGERPRINT, 1.0)
        return None

    def _match_files(self, scan: DiscScan) -> TitleMatch | None:
        present = {f.path.lower() for f in scan.files}
        best: TitleMatch | None = None
        for title in self.titles:
            if not title.files:
                continue
            wanted = {f.lower().replace("\\", "/") for f in title.files}
            hits = len(wanted & present)
            if hits == len(wanted):
                score = 0.95 + 0.01 * min(len(wanted), 4)
                if best is None or score > best.score:
                    best = TitleMatch(title, MatchKind.FILES, min(score, 0.99))
        return best

    def _match_volume_label(self, scan: DiscScan) -> TitleMatch | None:
        label = (scan.volume_label or "").strip().lower()
        if not label:
            return None
        for title in self.titles:
            if any(label == known.strip().lower() for known in title.volume_labels):
                return TitleMatch(title, MatchKind.VOLUME_LABEL, 0.9)
        return None

    def _match_fuzzy_name(self, scan: DiscScan) -> TitleMatch | None:
        label = _normalise(scan.volume_label or "")
        if len(label) < 4:
            return None
        best: TitleMatch | None = None
        for title in self.titles:
            candidates = [title.name, *title.volume_labels]
            for candidate in candidates:
                score = difflib.SequenceMatcher(
                    None, label, _normalise(candidate)
                ).ratio()
                if score >= FUZZY_THRESHOLD and (best is None or score > best.score):
                    best = TitleMatch(title, MatchKind.FUZZY_NAME, round(score, 3))
        return best

    # -- construction ------------------------------------------------------ #

    @classmethod
    def from_payload(cls, payload: Any) -> TitleDatabase:
        """Validate and build a database from parsed JSON."""
        validate_titles(payload)
        return cls(
            titles=tuple(Title.from_dict(entry) for entry in payload["titles"]),
            updated=str(payload.get("updated", "")),
        )

    @classmethod
    def from_json(cls, text: str) -> TitleDatabase:
        try:
            payload = json.loads(text)
        except ValueError as exc:
            raise ValidationError(f"not valid JSON: {exc}") from exc
        return cls.from_payload(payload)


def load_path(path: Path | str) -> TitleDatabase:
    """Load and validate a title database from a file."""
    return TitleDatabase.from_json(Path(path).read_text(encoding="utf-8"))


def load_bundled() -> TitleDatabase:
    """The database that ships inside the package."""
    data = resources.files("flashgames.titledb.data").joinpath(BUNDLED_RESOURCE)
    return TitleDatabase.from_json(data.read_text(encoding="utf-8"))


def load_effective(user_overlay: Path | str | None = None) -> TitleDatabase:
    """Bundled database, with a downloaded or hand-edited overlay merged over it."""
    database = load_bundled()
    if user_overlay is None:
        return database
    overlay_path = Path(user_overlay)
    if not overlay_path.exists():
        return database
    try:
        return database.merge(load_path(overlay_path))
    except ValidationError as exc:
        log.warning("ignoring invalid title database overlay %s: %s", overlay_path, exc)
        return database


def search_urls(name: str) -> dict[str, str]:
    """Search links for a title.

    Deliberately *search* URLs rather than stored object ids: a wrong AppDB id
    sends the user to somebody else's game, and there is no way to verify ids
    offline. A search always lands somewhere useful.
    """
    query = quote_plus(name)
    return {
        "WineHQ AppDB": (
            "https://appdb.winehq.org/objectManager.php"
            f"?sClass=application&sTitle=Browse+Applications&sOrderBy=appName&sSearch={query}"
        ),
        "PCGamingWiki": f"https://www.pcgamingwiki.com/w/index.php?search={query}",
        "ProtonDB": f"https://www.protondb.com/search?q={query}",
    }


def with_confirmed_drm(title: Title, scheme: str | None) -> Title:
    """Return ``title`` with the DRM the Disc Doctor actually observed."""
    if scheme is None or scheme == title.drm_scheme:
        return title
    return replace(title, drm_scheme=scheme, drm_confirmed=True)
