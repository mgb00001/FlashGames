"""The bundled title database, its schema, and disc matching."""

from __future__ import annotations

from pathlib import Path

import pytest

from flashgames.core.models import DiscFile, DiscScan, WindowsVersion
from flashgames.titledb.loader import (
    MatchKind,
    TitleDatabase,
    load_bundled,
    load_effective,
    load_path,
    search_urls,
)
from flashgames.titledb.schema import PATCH_SOURCES, ValidationError

#: The seven discs on the test shelf, as title ids.
TEST_SHELF = (
    "sega-mega-drive-classic-collection-vol-3",
    "doctor-watson-treasure-island",
    "the-sims-2-fastlane-stuff",
    "the-sims-3-supernatural",
    "the-sims-2-university",
    "the-sims-3-town-life-stuff",
    "jazz-jackrabbit-2",
)


def _scan(**kwargs: object) -> DiscScan:
    defaults: dict[str, object] = {
        "root": "/media/tester/DISC",
        "fingerprint": "fg1:" + "0" * 64,
    }
    defaults.update(kwargs)
    return DiscScan(**defaults)  # type: ignore[arg-type]


# --------------------------------------------------------------------------- #
# The bundled database
# --------------------------------------------------------------------------- #


def test_bundled_database_validates() -> None:
    database = load_bundled()

    assert database.titles
    assert database.updated


@pytest.mark.parametrize("title_id", TEST_SHELF)
def test_every_test_shelf_disc_is_in_the_database(title_id: str) -> None:
    assert load_bundled().by_id(title_id) is not None


def test_sims_addons_resolve_to_the_base_game_prefix() -> None:
    database = load_bundled()

    for title_id, expected_base in [
        ("the-sims-2-university", "the-sims-2"),
        ("the-sims-2-fastlane-stuff", "the-sims-2"),
        ("the-sims-3-supernatural", "the-sims-3"),
        ("the-sims-3-town-life-stuff", "the-sims-3"),
    ]:
        title = database.by_id(title_id)
        assert title is not None
        assert title.is_addon
        # An add-on must share the base game's prefix; its own would be empty.
        assert database.prefix_group_for(title) == expected_base


def test_a_standalone_title_gets_its_own_prefix() -> None:
    database = load_bundled()
    title = database.by_id("jazz-jackrabbit-2")

    assert title is not None
    assert not title.is_addon
    assert database.prefix_group_for(title) == "jazz-jackrabbit-2"


def test_every_addon_names_a_base_game_that_exists() -> None:
    database = load_bundled()

    for title in database.titles:
        if title.requires_base is not None:
            assert database.base_of(title) is not None, title.id


def test_verified_entries_are_backed_by_a_real_disc() -> None:
    # `verified` means a physical disc has been in a drive and its identity recorded.
    # The flag is only allowed to be true where that evidence is present, so the
    # database can never imply a guess was confirmed.
    for title in load_bundled().titles:
        if title.verified:
            assert title.fingerprints, (
                f"{title.id} claims to be verified but records no fingerprint"
            )


def test_unverified_entries_do_not_claim_confirmed_drm() -> None:
    # The converse: a scheme inferred from the publisher and era must stay marked
    # unconfirmed until a real disc has shown it.
    for title in load_bundled().titles:
        if not title.verified:
            assert not title.drm_confirmed, (
                f"{title.id} confirms its DRM but has never been scanned"
            )


def test_bundled_titles_carry_useful_notes() -> None:
    for title in load_bundled().titles:
        assert len(title.notes) > 40, title.id


def test_jazz_jackrabbit_gets_a_virtual_desktop() -> None:
    title = load_bundled().by_id("jazz-jackrabbit-2")

    assert title is not None
    assert title.wine.virtual_desktop == "640x480"
    assert title.wine.windows_version is WindowsVersion.XP


def test_no_bundled_patch_urls_are_invented() -> None:
    # Patch entries require a verified sha256; none may be guessed at.
    assert all(t.patches == () for t in load_bundled().titles)


# --------------------------------------------------------------------------- #
# Schema validation
# --------------------------------------------------------------------------- #


def test_schema_rejects_a_third_patch_source() -> None:
    payload = {
        "schema": 1,
        "titles": [
            {
                "id": "x",
                "name": "X",
                "patches": [
                    {
                        "label": "Somebody's crack",
                        "url": "https://example.invalid/x.zip",
                        "sha256": "a" * 64,
                        "patch_source": "third_party",
                    }
                ],
            }
        ],
    }

    with pytest.raises(ValidationError):
        TitleDatabase.from_payload(payload)


def test_only_two_patch_sources_exist() -> None:
    assert PATCH_SOURCES == ("official", "community_docs")


def test_schema_requires_a_patch_checksum() -> None:
    payload = {
        "schema": 1,
        "titles": [
            {
                "id": "x",
                "name": "X",
                "patches": [
                    {
                        "label": "Patch",
                        "url": "https://example.invalid/x.zip",
                        "patch_source": "official",
                    }
                ],
            }
        ],
    }

    with pytest.raises(ValidationError):
        TitleDatabase.from_payload(payload)


def test_schema_rejects_a_non_https_patch_url() -> None:
    payload = {
        "schema": 1,
        "titles": [
            {
                "id": "x",
                "name": "X",
                "patches": [
                    {
                        "label": "Patch",
                        "url": "http://example.invalid/x.zip",
                        "sha256": "a" * 64,
                        "patch_source": "official",
                    }
                ],
            }
        ],
    }

    with pytest.raises(ValidationError):
        TitleDatabase.from_payload(payload)


def test_schema_rejects_an_unknown_field() -> None:
    with pytest.raises(ValidationError):
        TitleDatabase.from_payload(
            {"schema": 1, "titles": [{"id": "x", "name": "X", "exploit": "yes"}]}
        )


def test_schema_rejects_a_future_version() -> None:
    with pytest.raises(ValidationError):
        TitleDatabase.from_payload({"schema": 2, "titles": []})


def test_invalid_json_is_reported_as_a_validation_error() -> None:
    with pytest.raises(ValidationError):
        TitleDatabase.from_json("{not json")


def test_duplicate_ids_are_refused() -> None:
    with pytest.raises(ValidationError):
        TitleDatabase.from_payload(
            {
                "schema": 1,
                "titles": [{"id": "x", "name": "One"}, {"id": "x", "name": "Two"}],
            }
        )


# --------------------------------------------------------------------------- #
# Matching
# --------------------------------------------------------------------------- #


@pytest.fixture
def database() -> TitleDatabase:
    return TitleDatabase.from_payload(
        {
            "schema": 1,
            "updated": "2026-07-25",
            "titles": [
                {
                    "id": "example-game-2003",
                    "name": "Example Game",
                    "year": 2003,
                    "match": {
                        "fingerprints": ["fg1:" + "1" * 64],
                        "volume_labels": ["EXAMPLE_GAME"],
                        "files": ["EXAMPLE/GAME.EXE"],
                    },
                },
                {"id": "other-game", "name": "Completely Different Thing"},
            ],
        }
    )


def test_fingerprint_match_is_exact(database: TitleDatabase) -> None:
    found = database.match(_scan(fingerprint="fg1:" + "1" * 64))

    assert found is not None
    assert found.kind is MatchKind.FINGERPRINT
    assert found.is_exact
    assert found.score == 1.0


def test_file_match_is_case_insensitive(database: TitleDatabase) -> None:
    found = database.match(_scan(files=(DiscFile(path="Example/Game.exe", size=1024),)))

    assert found is not None
    assert found.kind is MatchKind.FILES
    assert found.title.id == "example-game-2003"


def test_volume_label_match(database: TitleDatabase) -> None:
    found = database.match(_scan(volume_label="example_game"))

    assert found is not None
    assert found.kind is MatchKind.VOLUME_LABEL
    assert not found.is_exact


def test_fuzzy_name_match_ignores_punctuation(database: TitleDatabase) -> None:
    found = database.match(_scan(volume_label="THE EXAMPLE-GAME"))

    assert found is not None
    assert found.kind is MatchKind.FUZZY_NAME
    assert found.title.id == "example-game-2003"


def test_no_match_returns_none(database: TitleDatabase) -> None:
    assert database.match(_scan(volume_label="SOMETHING_ELSE_ENTIRELY")) is None


def test_a_short_label_does_not_fuzzy_match(database: TitleDatabase) -> None:
    assert database.match(_scan(volume_label="EG")) is None


def test_fingerprint_wins_over_a_conflicting_label(database: TitleDatabase) -> None:
    found = database.match(
        _scan(fingerprint="fg1:" + "1" * 64, volume_label="COMPLETELY DIFFERENT THING")
    )

    assert found is not None
    assert found.kind is MatchKind.FINGERPRINT


# --------------------------------------------------------------------------- #
# Merging and overlays
# --------------------------------------------------------------------------- #


def test_merge_replaces_by_id(database: TitleDatabase) -> None:
    overlay = TitleDatabase.from_payload(
        {
            "schema": 1,
            "updated": "2026-08-01",
            "titles": [{"id": "example-game-2003", "name": "Example Game (revised)"}],
        }
    )

    merged = database.merge(overlay)
    title = merged.by_id("example-game-2003")

    assert title is not None
    assert title.name == "Example Game (revised)"
    assert len(merged.titles) == len(database.titles)
    assert merged.updated == "2026-08-01"


def test_overlay_is_merged_over_the_bundled_database(tmp_path: Path) -> None:
    overlay = tmp_path / "titles.json"
    overlay.write_text(
        '{"schema": 1, "titles": [{"id": "jazz-jackrabbit-2", '
        '"name": "Jazz Jackrabbit 2", "verified": true, '
        '"match": {"volume_labels": ["JAZZ2"]}}]}',
        encoding="utf-8",
    )

    database = load_effective(overlay)
    title = database.by_id("jazz-jackrabbit-2")

    assert title is not None
    assert title.verified
    assert title.volume_labels == ("JAZZ2",)


def test_an_invalid_overlay_is_ignored_rather_than_fatal(tmp_path: Path) -> None:
    overlay = tmp_path / "titles.json"
    overlay.write_text('{"schema": 99}', encoding="utf-8")

    database = load_effective(overlay)

    assert database.titles == load_bundled().titles


def test_a_missing_overlay_is_fine(tmp_path: Path) -> None:
    assert load_effective(tmp_path / "absent.json").titles == load_bundled().titles


def test_load_path_reads_a_file(tmp_path: Path) -> None:
    target = tmp_path / "db.json"
    target.write_text('{"schema": 1, "titles": []}', encoding="utf-8")

    assert load_path(target).titles == ()


# --------------------------------------------------------------------------- #


def test_search_urls_are_searches_not_guessed_ids() -> None:
    urls = search_urls("The Sims 2: University")

    assert set(urls) == {"WineHQ AppDB", "PCGamingWiki", "ProtonDB"}
    for url in urls.values():
        assert url.startswith("https://")
        assert "Sims" in url
