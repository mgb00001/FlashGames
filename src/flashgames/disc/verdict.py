"""Turn detector findings and a title-database match into an honest verdict.

The rule that matters most here is the one from the plan's design principles: be
honest about failure. If a disc cannot work, this module says so immediately and in
plain English, rather than sending someone off to spend an afternoon on it.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

from flashgames.core.log import get_logger
from flashgames.core.models import (
    Action,
    ActionKind,
    DiscReport,
    DiscScan,
    Finding,
    Playability,
    WineArch,
)
from flashgames.disc import drm
from flashgames.disc.drm import disccheck
from flashgames.titledb.loader import Title, TitleDatabase, search_urls

__all__ = ["MAX_ACTIONS", "Rules", "build_disc_report", "load_rules"]

log = get_logger(__name__)

RULES_RESOURCE = "rules.toml"

#: The Disc Doctor card shows at most three suggested actions (plan section 8).
MAX_ACTIONS = 3


@dataclass(frozen=True, slots=True)
class Rules:
    """Tunable thresholds and scheme-to-playability mapping."""

    protection_confidence: float = 0.5
    mention_confidence: float = 0.25
    unreadable_sectors: int = 3
    schemes: dict[str, str] = field(default_factory=dict)
    patched_default: str = "amber"
    known_good_verdicts: tuple[str, ...] = ("platinum", "gold")

    def playability_for(self, scheme: str) -> Playability:
        return Playability(self.schemes.get(scheme, "red"))

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> Rules:
        confidence = payload.get("confidence", {})
        thresholds = payload.get("thresholds", {})
        wine = payload.get("wine", {})
        return cls(
            protection_confidence=float(confidence.get("protection", 0.5)),
            mention_confidence=float(confidence.get("mention", 0.25)),
            unreadable_sectors=int(thresholds.get("unreadable_sectors", 3)),
            schemes={str(k): str(v) for k, v in payload.get("schemes", {}).items()},
            patched_default=str(payload.get("patched", {}).get("default", "amber")),
            known_good_verdicts=tuple(
                wine.get("known_good_verdicts", ("platinum", "gold"))
            ),
        )


def load_rules(path: Path | str | None = None) -> Rules:
    """Load the bundled rules, or a user override at ``path``."""
    if path is not None:
        candidate = Path(path)
        if candidate.exists():
            try:
                return Rules.from_payload(tomllib.loads(candidate.read_text("utf-8")))
            except (OSError, tomllib.TOMLDecodeError) as exc:
                log.warning("ignoring invalid rules file %s: %s", candidate, exc)

    resource = resources.files("flashgames.data").joinpath(RULES_RESOURCE)
    return Rules.from_payload(tomllib.loads(resource.read_text(encoding="utf-8")))


def _protection_findings(findings: tuple[Finding, ...], rules: Rules) -> list[Finding]:
    return [
        f
        for f in findings
        if f.scheme != disccheck.SCHEME and f.confidence >= rules.protection_confidence
    ]


def _physical_protection(scan: DiscScan, rules: Rules) -> bool:
    return scan.deep_probe_ran and scan.unreadable_regions >= rules.unreadable_sectors


def build_disc_report(
    scan: DiscScan,
    *,
    database: TitleDatabase | None = None,
    rules: Rules | None = None,
) -> DiscReport:
    """Combine scan, detectors and title database into a DiscReport."""
    active_rules = rules or load_rules()
    findings = drm.detect_all(scan)
    protection = _protection_findings(findings, active_rules)
    primary = protection[0] if protection else None

    match = database.match(scan) if database is not None else None
    title = match.title if match is not None else None

    playability = _playability(primary, title, active_rules, scan, findings)
    explanation = _explain(
        playability,
        primary,
        title,
        match_is_exact=bool(match and match.is_exact),
        scan=scan,
        rules=active_rules,
    )
    actions = _actions(playability, primary, title, database, scan)

    wine = title.wine if title is not None else None
    return DiscReport(
        scan=scan,
        findings=findings,
        playability=playability,
        explanation=explanation,
        actions=actions,
        title_id=title.id if title else None,
        title_name=title.name if title else None,
        windows_version=wine.windows_version if wine else None,
        wine_arch=wine.arch if wine else WineArch.WIN32,
        winetricks=wine.winetricks if wine else (),
    )


def _playability(
    primary: Finding | None,
    title: Title | None,
    rules: Rules,
    scan: DiscScan,
    findings: tuple[Finding, ...],
) -> Playability:
    # A title WineHQ rates platinum or gold works regardless of what the disc
    # carries, because somebody has already got it running.
    if title is not None and title.wine.verdict in rules.known_good_verdicts:
        return Playability.GREEN

    if primary is not None:
        worst = rules.playability_for(primary.scheme)
        if worst is Playability.RED and title is not None and title.official_patches:
            return Playability(rules.patched_default)
        return worst

    if _physical_protection(scan, rules):
        return Playability.AMBER

    if any(f.scheme == disccheck.SCHEME for f in findings):
        return Playability.GREEN

    # Nothing found at all: no protection, but also no autorun and no installer.
    if not scan.files:
        return Playability.UNKNOWN
    if scan.installers or scan.candidate_exes:
        return Playability.GREEN
    return Playability.UNKNOWN


def _explain(
    playability: Playability,
    primary: Finding | None,
    title: Title | None,
    *,
    match_is_exact: bool,
    scan: DiscScan,
    rules: Rules,
) -> str:
    parts: list[str] = []

    if title is not None:
        if match_is_exact:
            parts.append(f"This is {title.display_name}.")
        else:
            parts.append(f"This looks like {title.display_name}.")
    elif scan.volume_label:
        parts.append(f"Disc label: {scan.volume_label}.")

    if primary is not None:
        parts.append(drm.explanation(primary.scheme))
        if title is not None and title.official_patches:
            parts.append(
                "The good news: there's an official patch for this title that removes "
                "the disc check, and FlashGames can fetch it for you."
            )
    elif playability is Playability.GREEN:
        parts.append(disccheck.EXPLANATION)
    elif playability is Playability.UNKNOWN:
        parts.append(
            "We couldn't find anything on this disc that identifies it, and no copy "
            "protection either. That's not a bad sign — it's just unfamiliar. "
            "Worth a try."
        )

    if _physical_protection(scan, rules):
        parts.append(
            f"{scan.unreadable_regions} of the sectors we sampled couldn't be read. "
            "That is usually deliberate: the protection lives in damaged sectors. It "
            "also means a copy of this disc will not include them, so the game may "
            "still ask for the original."
        )

    if title is not None and title.is_addon:
        parts.append(
            "This is an add-on, so it installs into the base game's folder rather "
            "than on its own. Install the base game first and FlashGames will put "
            "this one alongside it."
        )

    if title is not None and title.notes:
        parts.append(title.notes)

    if (
        title is not None
        and title.drm_scheme
        and not title.drm_confirmed
        and primary is None
    ):
        parts.append(
            f"Our records expect {drm.display_name(title.drm_scheme)} on this title, "
            "but we didn't find it on this disc — pressings differ, and yours may be "
            "a later one. We'll go by what's actually here."
        )

    return " ".join(part.strip() for part in parts if part.strip())


def _actions(
    playability: Playability,
    primary: Finding | None,
    title: Title | None,
    database: TitleDatabase | None,
    scan: DiscScan,
) -> tuple[Action, ...]:
    """Ordered by usefulness; the card shows the first :data:`MAX_ACTIONS`."""
    actions: list[Action] = []

    if title is not None:
        for patch in title.official_patches:
            actions.append(
                Action(
                    kind=ActionKind.DOWNLOAD_PATCH,
                    label="Get the official patch",
                    detail=patch.label,
                    url=patch.url,
                    payload={"sha256": patch.sha256, "source": patch.patch_source},
                )
            )

    if playability in (Playability.GREEN, Playability.AMBER, Playability.UNKNOWN):
        base_missing = (
            title is not None
            and title.is_addon
            and database is not None
            and database.base_of(title) is not None
        )
        prefix_group = (
            database.prefix_group_for(title)
            if title is not None and database is not None
            else (title.id if title is not None else None)
        )
        actions.append(
            Action(
                kind=ActionKind.INSTALL_GAME,
                label="Install this game"
                if not base_missing
                else "Install this add-on",
                detail=(
                    "Runs the disc's installer in its own private Windows folder."
                    if not base_missing
                    else "Goes into the base game's folder, so install that first."
                ),
                payload={
                    "installer": scan.installers[0]
                    if scan.installers
                    else scan.autorun_target,
                    "prefix_group": prefix_group,
                },
            )
        )

    if title is not None and title.wine.winetricks:
        actions.append(
            Action(
                kind=ActionKind.INSTALL_RUNTIMES,
                label="Install the runtimes this game needs",
                detail=", ".join(title.wine.winetricks),
                payload={"verbs": list(title.wine.winetricks)},
            )
        )

    if title is not None:
        actions.append(
            Action(
                kind=ActionKind.SET_WINDOWS_VERSION,
                label=f"Pretend to be Windows {_windows_label(title)}",
                detail="The Windows version this game expects.",
                payload={"windows_version": str(title.wine.windows_version)},
            )
        )

    if playability is Playability.RED:
        actions.append(
            Action(
                kind=ActionKind.SUGGEST_XP_VM,
                label="How to run this in a Windows XP virtual machine",
                detail="The reliable route for discs Wine can't handle.",
            )
        )

    if primary is not None:
        docs = drm.get_detector(primary.scheme)
        if docs is not None and docs.docs_url:
            actions.append(
                Action(
                    kind=ActionKind.OPEN_URL,
                    label=f"Read about {docs.display_name}",
                    detail="Community documentation on this protection scheme.",
                    url=docs.docs_url,
                )
            )

    name = title.name if title is not None else (scan.volume_label or "")
    if name:
        for label, url in search_urls(name).items():
            actions.append(
                Action(
                    kind=ActionKind.OPEN_URL,
                    label=f"Look this game up on {label}",
                    detail="Other people's notes on getting it running.",
                    url=url,
                )
            )

    actions.append(
        Action(
            kind=ActionKind.RIP_TO_ISO,
            label="Copy this disc to your hard drive first",
            detail="Recommended if the disc is scratched, or if you want to play "
            "without getting the disc out every time.",
        )
    )

    return tuple(actions)


def _windows_label(title: Title) -> str:
    return {"xp": "XP", "vista": "Vista", "win7": "7"}.get(
        str(title.wine.windows_version), "XP"
    )
