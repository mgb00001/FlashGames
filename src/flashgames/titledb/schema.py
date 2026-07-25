"""JSON Schema for ``titles.json``.

The database is refreshed from a URL, so it is validated before it is merged and
nothing in it is ever executed. Two constraints are load-bearing rather than
cosmetic:

* ``patch_source`` is an enum of exactly ``official`` and ``community_docs`` —
  there is deliberately no third category (plan section 4.3).
* every patch entry requires a ``sha256``, which is verified before the download is
  used.
"""

from __future__ import annotations

from typing import Any

__all__ = ["PATCH_SOURCES", "TITLES_SCHEMA", "ValidationError", "validate_titles"]

PATCH_SOURCES = ("official", "community_docs")

WINE_VERDICTS = ("platinum", "gold", "silver", "bronze", "garbage", "untested")

TITLES_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "FlashGames title database",
    "type": "object",
    "required": ["schema", "titles"],
    "additionalProperties": False,
    "properties": {
        "schema": {"const": 1},
        "updated": {"type": "string"},
        "titles": {"type": "array", "items": {"$ref": "#/$defs/title"}},
    },
    "$defs": {
        "title": {
            "type": "object",
            "required": ["id", "name"],
            "additionalProperties": False,
            "properties": {
                "id": {"type": "string", "pattern": "^[a-z0-9][a-z0-9-]*$"},
                "name": {"type": "string", "minLength": 1},
                "year": {"type": ["integer", "null"], "minimum": 1980, "maximum": 2100},
                "publisher": {"type": "string"},
                # Set once a real disc has been scanned and the settings confirmed.
                "verified": {"type": "boolean"},
                # Add-ons install into the base game's prefix, not their own.
                "requires_base": {"type": ["string", "null"]},
                "prefix_group": {"type": ["string", "null"]},
                "match": {"$ref": "#/$defs/match"},
                "drm": {"$ref": "#/$defs/drm"},
                "wine": {"$ref": "#/$defs/wine"},
                "patches": {"type": "array", "items": {"$ref": "#/$defs/patch"}},
                "notes": {"type": "string"},
            },
        },
        "match": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "fingerprints": {
                    "type": "array",
                    "items": {"type": "string", "pattern": "^fg1:[0-9a-f]{64}$"},
                },
                "volume_labels": {"type": "array", "items": {"type": "string"}},
                "files": {"type": "array", "items": {"type": "string"}},
            },
        },
        "drm": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "scheme": {"type": ["string", "null"]},
                "version": {"type": ["string", "null"]},
                # False means "expected from the publisher and era, not yet seen on
                # a real disc" — the Disc Doctor's own finding always wins.
                "confirmed": {"type": "boolean"},
            },
        },
        "wine": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "windows_version": {"enum": ["xp", "vista", "win7"]},
                "arch": {"enum": ["win32", "win64"]},
                "winetricks": {"type": "array", "items": {"type": "string"}},
                "dll_overrides": {
                    "type": "object",
                    "additionalProperties": {"type": "string"},
                },
                "virtual_desktop": {"type": ["string", "null"]},
                "appdb_url": {"type": ["string", "null"]},
                "verdict": {"enum": list(WINE_VERDICTS)},
                "cpu_affinity": {"type": ["integer", "null"], "minimum": 1},
                "mouse_warp_override": {"enum": ["enable", "disable", "force"]},
            },
        },
        "patch": {
            "type": "object",
            "required": ["label", "url", "sha256", "patch_source"],
            "additionalProperties": False,
            "properties": {
                "kind": {"type": "string"},
                "label": {"type": "string", "minLength": 1},
                "url": {"type": "string", "pattern": "^https://"},
                "sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
                "patch_source": {"enum": list(PATCH_SOURCES)},
            },
        },
    },
}


class ValidationError(ValueError):
    """The title database did not match the schema."""


def validate_titles(payload: Any) -> None:
    """Validate ``payload`` against :data:`TITLES_SCHEMA`.

    ``jsonschema`` is imported lazily so that a stripped-down install can still
    load the bundled database, which is validated in CI anyway.
    """
    try:
        import jsonschema
    except ImportError:  # pragma: no cover - exercised only on minimal installs
        _validate_minimally(payload)
        return

    try:
        jsonschema.validate(payload, TITLES_SCHEMA)
    except jsonschema.ValidationError as exc:
        path = "/".join(str(part) for part in exc.absolute_path) or "<root>"
        raise ValidationError(f"{path}: {exc.message}") from exc


def _validate_minimally(payload: Any) -> None:
    """Structural fallback: enough to refuse obviously wrong data."""
    if not isinstance(payload, dict) or payload.get("schema") != 1:
        raise ValidationError('expected an object with "schema": 1')
    titles = payload.get("titles")
    if not isinstance(titles, list):
        raise ValidationError("titles must be an array")
    for index, title in enumerate(titles):
        if not isinstance(title, dict) or not title.get("id") or not title.get("name"):
            raise ValidationError(f"titles/{index}: needs an id and a name")
        for patch in title.get("patches", []) or []:
            if not isinstance(patch, dict):
                raise ValidationError(f"titles/{index}: malformed patch entry")
            if patch.get("patch_source") not in PATCH_SOURCES:
                raise ValidationError(
                    f"titles/{index}: patch_source must be one of {PATCH_SOURCES}"
                )
