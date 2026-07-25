"""Record what a real disc taught us back into a title database.

Plan section 13 step 2 asks for this: capturing seven discs by hand means copying a
fingerprint and a volume label into ``titles.json`` fourteen times, which is exactly
the kind of transcription a person gets wrong. ``flashgames scan --learn`` writes the
match keys itself.

By default it writes the *user overlay* at ``~/.cache/flashgames/titles.json``, which
``load_effective`` merges over the bundled database. Maintainers capturing ground
truth for the shipped seed database pass ``--into`` to target that file instead.

What it deliberately does not do: invent a patch URL, guess a Wine setting, or set
``verified`` on a title whose game has never been launched. It records disc identity
and the protection scheme actually detected — facts — and leaves judgement alone.
"""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from flashgames.core.log import get_logger
from flashgames.core.models import DiscReport
from flashgames.titledb.loader import Title, TitleDatabase
from flashgames.titledb.schema import validate_titles

__all__ = ["LearnOutcome", "learn_disc", "merge_match_keys"]

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class LearnOutcome:
    """What ``--learn`` changed, so the CLI can report it honestly."""

    path: Path
    title_id: str
    created_entry: bool
    added_fingerprint: bool
    added_label: bool
    added_file: bool
    confirmed_drm: str | None

    @property
    def changed(self) -> bool:
        return (
            self.created_entry
            or self.added_fingerprint
            or self.added_label
            or self.added_file
            or self.confirmed_drm is not None
        )

    def describe(self) -> str:
        if not self.changed:
            return f"{self.title_id}: already recorded, nothing to add."
        parts: list[str] = []
        if self.created_entry:
            parts.append("created the entry")
        if self.added_fingerprint:
            parts.append("recorded the fingerprint")
        if self.added_label:
            parts.append("recorded the disc label")
        if self.added_file:
            parts.append("recorded an identifying file")
        if self.confirmed_drm:
            parts.append(f"confirmed {self.confirmed_drm}")
        return f"{self.title_id}: {', '.join(parts)}."


def _load_document(path: Path) -> dict[str, Any]:
    """Read an existing database document, or start a fresh one."""
    if not path.exists():
        return {"schema": 1, "titles": []}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        msg = f"could not read {path}: {exc}"
        raise ValueError(msg) from exc
    if not isinstance(payload, dict):
        msg = f"{path} is not a title database"
        raise ValueError(msg)
    payload.setdefault("schema", 1)
    if not isinstance(payload.get("titles"), list):
        payload["titles"] = []
    return payload


def _entry_for(document: dict[str, Any], title_id: str) -> dict[str, Any] | None:
    titles = document["titles"]
    assert isinstance(titles, list)
    for entry in titles:
        if isinstance(entry, dict) and entry.get("id") == title_id:
            return entry
    return None


#: Names too common to identify anything — half the shelf has a setup.exe.
GENERIC_EXES = frozenset(
    {"setup.exe", "install.exe", "autorun.exe", "start.exe", "launcher.exe"}
)

#: Updaters and patchers. Deliberately excluded: their contents change between
#: pressings and re-releases of the same title, so matching on one is a false
#: negative waiting to happen.
UPDATER_MARKERS = ("upd", "patch", "update", "setup", "uninst", "ereg")


def _is_weak_key(path: str) -> bool:
    basename = path.rsplit("/", 1)[-1].lower()
    if basename in GENERIC_EXES:
        return True
    stem = basename.removesuffix(".exe")
    return any(marker in stem for marker in UPDATER_MARKERS)


def _identifying_file(report: DiscReport) -> str | None:
    """A path distinctive enough to recognise this disc by, if one stands out.

    Prefers the largest real executable the PE pass looked at — on a game disc that
    is the game itself, which is both distinctive and stable across pressings. An
    updater or a generic ``setup.exe`` is rejected even though it may sort first in
    ``candidate_exes``.
    """
    scan = report.scan
    executables = [
        pe
        for pe in scan.pe
        if pe.is_pe
        and "/" in pe.path
        and pe.path != scan.autorun_target
        and not _is_weak_key(pe.path)
    ]
    if executables:
        return max(executables, key=lambda pe: pe.size).path

    for candidate in scan.candidate_exes:
        if "/" in candidate and not _is_weak_key(candidate):
            return candidate
    return None


def merge_match_keys(
    entry: dict[str, Any],
    report: DiscReport,
    *,
    confirm_drm: bool = True,
) -> tuple[bool, bool, bool, str | None]:
    """Add this disc's match keys to ``entry`` in place.

    Returns ``(added_fingerprint, added_label, added_file, confirmed_scheme)``.
    Existing values are never replaced — a title legitimately has one fingerprint
    per disc, and a multi-disc set accumulates them.
    """
    scan = report.scan
    match = entry.setdefault("match", {})
    if not isinstance(match, dict):
        match = {}
        entry["match"] = match

    added_fingerprint = False
    fingerprints = match.setdefault("fingerprints", [])
    if isinstance(fingerprints, list) and scan.fingerprint not in fingerprints:
        fingerprints.append(scan.fingerprint)
        added_fingerprint = True

    added_label = False
    if scan.volume_label:
        labels = match.setdefault("volume_labels", [])
        if isinstance(labels, list) and scan.volume_label not in labels:
            labels.append(scan.volume_label)
            added_label = True

    added_file = False
    identifying = _identifying_file(report)
    if identifying is not None:
        files = match.setdefault("files", [])
        if isinstance(files, list) and identifying not in files:
            files.append(identifying)
            added_file = True

    # Drop empty lists rather than shipping noise.
    for key in ("fingerprints", "volume_labels", "files"):
        if key in match and not match[key]:
            del match[key]

    confirmed: str | None = None
    scheme = report.drm_scheme
    if confirm_drm and scheme is not None:
        drm = entry.setdefault("drm", {})
        if isinstance(drm, dict) and not (
            drm.get("scheme") == scheme and drm.get("confirmed") is True
        ):
            drm["scheme"] = scheme
            drm["confirmed"] = True
            drm.setdefault("version", None)
            confirmed = scheme

    return added_fingerprint, added_label, added_file, confirmed


def learn_disc(
    report: DiscReport,
    *,
    path: Path,
    title_id: str,
    name: str | None = None,
    database: TitleDatabase | None = None,
) -> LearnOutcome:
    """Write this disc's match keys into the database document at ``path``.

    The document is validated against the JSON Schema *before* it replaces the
    original, and written via a temporary file, so a rejected edit leaves the
    existing database untouched.
    """
    document = _load_document(path)
    entry = _entry_for(document, title_id)
    created = entry is None

    if entry is None:
        known: Title | None = database.by_id(title_id) if database else None
        display = name or (known.name if known else None) or title_id
        entry = {"id": title_id, "name": display}
        titles = document["titles"]
        assert isinstance(titles, list)
        titles.append(entry)

    fingerprint, label, file_key, confirmed = merge_match_keys(entry, report)
    document["updated"] = dt.date.today().isoformat()

    outcome = LearnOutcome(
        path=path,
        title_id=title_id,
        created_entry=created,
        added_fingerprint=fingerprint,
        added_label=label,
        added_file=file_key,
        confirmed_drm=confirmed,
    )

    if not outcome.changed:
        return outcome

    validate_titles(document)  # raises before anything is written
    _write_atomic(path, json.dumps(document, indent=2) + "\n")
    log.info("recorded %s into %s", title_id, path)
    return outcome


def _write_atomic(path: Path, text: str) -> None:
    """Replace ``path`` only once the new content is fully on disk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)
