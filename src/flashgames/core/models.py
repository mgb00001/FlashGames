"""The data contracts every layer speaks.

Nothing in this module imports GTK, runs a subprocess, or touches the disk. It is
the vocabulary shared by the probe layer, the disc scanner, the CLI and the UI, so
it stays importable on any platform.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Self

__all__ = [
    "MINIMUM",
    "RECOMMENDED",
    "Action",
    "ActionKind",
    "CheckResult",
    "DiscFile",
    "DiscReport",
    "DiscScan",
    "Finding",
    "PeInfo",
    "Playability",
    "Requirements",
    "Status",
    "SystemReport",
    "Verdict",
    "WindowsVersion",
    "WineArch",
    "to_builtin",
]


# --------------------------------------------------------------------------- #
# Serialisation helper
# --------------------------------------------------------------------------- #


def to_builtin(value: Any) -> Any:
    """Recursively convert dataclasses/enums/tuples into JSON-safe builtins."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {
            f.name: to_builtin(getattr(value, f.name))
            for f in dataclasses.fields(value)
        }
    if isinstance(value, StrEnum):
        return str(value.value)
    if isinstance(value, dict):
        return {str(k): to_builtin(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        return [to_builtin(v) for v in value]
    return value


def _dumps(value: Any, *, indent: int | None = 2) -> str:
    return json.dumps(to_builtin(value), indent=indent, sort_keys=False)


# --------------------------------------------------------------------------- #
# Health check (feature 1)
# --------------------------------------------------------------------------- #


class Status(StrEnum):
    """Outcome of a single check, worst-last so ``max`` aggregates correctly."""

    PASS = "pass"
    UNKNOWN = "unknown"
    WARN = "warn"
    FAIL = "fail"

    @property
    def severity(self) -> int:
        return _STATUS_SEVERITY[self]

    @classmethod
    def worst(cls, statuses: Iterable[Status]) -> Status:
        """Return the most severe status in ``statuses``; PASS when empty."""
        return max(statuses, key=lambda s: _STATUS_SEVERITY[s], default=cls.PASS)


_STATUS_SEVERITY: dict[Status, int] = {
    Status.PASS: 0,
    Status.UNKNOWN: 1,
    Status.WARN: 2,
    Status.FAIL: 3,
}


class Verdict(StrEnum):
    """Overall readiness of the machine."""

    READY = "ready"
    READY_WITH_WARNINGS = "ready_with_warnings"
    BLOCKED = "blocked"

    @property
    def headline(self) -> str:
        return _VERDICT_HEADLINE[self]


_VERDICT_HEADLINE: dict[Verdict, str] = {
    Verdict.READY: "Your computer is ready to play.",
    Verdict.READY_WITH_WARNINGS: "Your computer will work, with a couple of caveats.",
    Verdict.BLOCKED: "Your computer can't run FlashGames yet.",
}


@dataclass(frozen=True, slots=True)
class CheckResult:
    """One row on the Health Check page."""

    key: str
    label: str
    status: Status
    detail: str
    raw: dict[str, Any] = field(default_factory=dict)
    remediation: str | None = None
    blocks_install: bool = False

    def __post_init__(self) -> None:
        if self.blocks_install and self.status is not Status.FAIL:
            msg = f"check {self.key!r} blocks install but is not FAIL"
            raise ValueError(msg)


@dataclass(frozen=True, slots=True)
class Requirements:
    """A tier of system requirements, compared against a SystemReport."""

    arch: str
    cpu_cores: int
    ram_mb: int
    free_disk_gb: int
    opengl_version: tuple[int, int]
    needs_optical: bool


MINIMUM = Requirements(
    arch="x86_64",
    cpu_cores=2,
    ram_mb=3500,
    free_disk_gb=20,
    opengl_version=(2, 1),
    needs_optical=False,  # ISO-only mode is a first-class path
)

RECOMMENDED = Requirements(
    arch="x86_64",
    cpu_cores=4,
    ram_mb=7500,
    free_disk_gb=60,
    opengl_version=(3, 3),
    needs_optical=True,
)


@dataclass(frozen=True, slots=True)
class SystemReport:
    """Aggregate of every check, plus the headline verdict."""

    generated_at: str
    checks: tuple[CheckResult, ...]
    verdict: Verdict
    app_version: str

    def check(self, key: str) -> CheckResult | None:
        return next((c for c in self.checks if c.key == key), None)

    @property
    def blockers(self) -> tuple[CheckResult, ...]:
        return tuple(c for c in self.checks if c.blocks_install)

    @property
    def warnings(self) -> tuple[CheckResult, ...]:
        return tuple(c for c in self.checks if c.status is Status.WARN)

    def to_json(self, *, indent: int | None = 2) -> str:
        return _dumps(self, indent=indent)

    @classmethod
    def from_checks(
        cls, checks: Iterable[CheckResult], *, generated_at: str, app_version: str
    ) -> Self:
        results = tuple(checks)
        if any(c.blocks_install for c in results):
            verdict = Verdict.BLOCKED
        elif any(
            c.status in (Status.WARN, Status.FAIL, Status.UNKNOWN) for c in results
        ):
            verdict = Verdict.READY_WITH_WARNINGS
        else:
            verdict = Verdict.READY
        return cls(
            generated_at=generated_at,
            checks=results,
            verdict=verdict,
            app_version=app_version,
        )


# --------------------------------------------------------------------------- #
# Disc scanning (feature 2b)
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class DiscFile:
    """One file on a disc. ``path`` is relative, '/'-separated, original case."""

    path: str
    size: int


@dataclass(frozen=True, slots=True)
class PeInfo:
    """What we learned by reading a Windows executable's headers."""

    path: str
    is_pe: bool
    machine: str = "unknown"
    sections: tuple[str, ...] = ()
    imports: tuple[str, ...] = ()
    entry_section: str | None = None
    size: int = 0
    code_size: int = 0
    overlay_size: int = 0
    has_sibling_icd: bool = False
    signatures: tuple[str, ...] = ()
    error: str | None = None

    @property
    def is_small_stub(self) -> bool:
        """A loader stub: tiny, and the real game lives in a sibling .icd."""
        return self.has_sibling_icd and self.size < 2_000_000


@dataclass(frozen=True, slots=True)
class Finding:
    """A DRM detector's opinion, with the evidence that produced it."""

    scheme: str
    confidence: float
    evidence: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not 0.0 <= self.confidence <= 1.0:
            msg = f"confidence for {self.scheme!r} out of range: {self.confidence}"
            raise ValueError(msg)


@dataclass(frozen=True, slots=True)
class DiscScan:
    """Everything the filesystem walk found, before any interpretation."""

    root: str
    fingerprint: str
    volume_label: str | None = None
    volume_set_id: str | None = None
    created_at_iso: str | None = None
    sector_count: int | None = None
    file_count: int = 0
    total_bytes: int = 0
    files: tuple[DiscFile, ...] = ()
    autorun_target: str | None = None
    autorun_icon: str | None = None
    installers: tuple[str, ...] = ()
    candidate_exes: tuple[str, ...] = ()
    pe: tuple[PeInfo, ...] = ()
    unreadable_regions: int = 0
    deep_probe_ran: bool = False

    def has_file(self, name: str) -> bool:
        """Case-insensitive test for a bare filename anywhere on the disc."""
        needle = name.lower()
        return any(f.path.lower().rsplit("/", 1)[-1] == needle for f in self.files)

    def find(self, name: str) -> tuple[str, ...]:
        """Every path whose basename matches ``name``, case-insensitively."""
        needle = name.lower()
        return tuple(
            f.path for f in self.files if f.path.lower().rsplit("/", 1)[-1] == needle
        )

    def has_dir(self, name: str) -> bool:
        needle = name.lower().strip("/") + "/"
        return any(f.path.lower().startswith(needle) for f in self.files)


class Playability(StrEnum):
    """How likely this disc is to actually play.

    The value is the machine token stored in ``games.playability``; ``summary`` is
    the plain-English phrase shown on the verdict badge.
    """

    GREEN = "green"
    AMBER = "amber"
    RED = "red"
    UNKNOWN = "unknown"

    @property
    def summary(self) -> str:
        return _PLAYABILITY_SUMMARY[self]


_PLAYABILITY_SUMMARY: dict[Playability, str] = {
    Playability.GREEN: "should just work",
    Playability.AMBER: "works with a fix we can guide you through",
    Playability.RED: "blocked by copy protection",
    Playability.UNKNOWN: "not in our database — worth a try",
}


class ActionKind(StrEnum):
    """The remediation buttons the Disc Doctor is allowed to offer."""

    INSTALL_RUNTIMES = "install_runtimes"
    SET_WINDOWS_VERSION = "set_windows_version"
    DOWNLOAD_PATCH = "download_patch"
    OPEN_URL = "open_url"
    RIP_TO_ISO = "rip_to_iso"
    INSTALL_GAME = "install_game"
    SUGGEST_XP_VM = "suggest_xp_vm"


@dataclass(frozen=True, slots=True)
class Action:
    """A suggested next step. ``payload`` is validated by whoever executes it."""

    kind: ActionKind
    label: str
    detail: str = ""
    url: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)


class WineArch(StrEnum):
    WIN32 = "win32"
    WIN64 = "win64"


class WindowsVersion(StrEnum):
    XP = "xp"
    VISTA = "vista"
    WIN7 = "win7"


@dataclass(frozen=True, slots=True)
class DiscReport:
    """The Disc Doctor's answer for one disc: what it is, and what to do."""

    scan: DiscScan
    findings: tuple[Finding, ...]
    playability: Playability
    explanation: str
    actions: tuple[Action, ...] = ()
    title_id: str | None = None
    title_name: str | None = None
    windows_version: WindowsVersion | None = None
    wine_arch: WineArch = WineArch.WIN32
    winetricks: tuple[str, ...] = ()

    @property
    def primary_finding(self) -> Finding | None:
        """The highest-confidence protection scheme, if any was detected."""
        real = [f for f in self.findings if f.scheme != "none"]
        if not real:
            return None
        return max(real, key=lambda f: f.confidence)

    @property
    def drm_scheme(self) -> str | None:
        found = self.primary_finding
        return found.scheme if found else None

    def to_json(self, *, indent: int | None = 2) -> str:
        return _dumps(self, indent=indent)
