"""Compute an ordered ProvisionPlan from a SystemReport.

This is the unprivileged half of feature 2a. It decides *what* needs doing by
reading the health check's findings, and emits a plan the helper can validate and
execute. Nothing here runs a command or needs a password.

Every step is skipped when the report already shows it satisfied — that is design
principle 3 (idempotent) applied before the helper is even invoked, so a machine
that only lacks `winetricks` gets a one-step plan and a much shorter prompt.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Self

from flashgames.core.models import Status, SystemReport, to_builtin
from flashgames.provision.actions import (
    Action,
    PlanRejected,
    validate_codename,
    validate_group,
    validate_packages,
    validate_user,
)

__all__ = ["ProvisionPlan", "ProvisionStep", "compute_plan"]


# The packages plan 4.1 step 7 installs together. Order is irrelevant to apt but
# stable here so the plan — and its tests — are deterministic.
TOOL_PACKAGES: tuple[str, ...] = (
    "gddrescue",
    "xorriso",
    "wodim",
    "cdrdao",
    "dvd+rw-tools",
    "udisks2",
    "mesa-utils",
    "cabextract",
    "p7zip-full",
)

WINE_PACKAGES: tuple[str, ...] = ("winehq-stable",)

#: Plan 4.1 step 5 fallback: no WineHQ repo reachable, so take the distro's Wine
#: with explicit 32-bit support and record a WARN.
WINE_FALLBACK_PACKAGES: tuple[str, ...] = ("wine", "wine32", "wine64")

EXTRA_PACKAGES: tuple[str, ...] = ("winetricks", "lutris")


@dataclass(frozen=True, slots=True)
class ProvisionStep:
    """One unit of privileged work.

    The step names an :class:`Action` and carries only constrained parameters —
    see :mod:`flashgames.provision.actions` for why it cannot carry a command.
    """

    id: str
    action: Action
    label: str
    packages: tuple[str, ...] = ()
    codename: str | None = None
    group: str | None = None
    user: str | None = None
    optional: bool = False

    def validate(self) -> ProvisionStep:
        """Re-check every field against the whitelist. Raises PlanRejected."""
        if self.action is Action.APT_INSTALL:
            validate_packages(self.packages)
        elif self.action is Action.ADD_WINE_SOURCES:
            validate_codename(self.codename)
        elif self.action is Action.ADD_USER_TO_GROUP:
            validate_group(self.group)
            validate_user(self.user)
        elif self.packages:
            msg = f"step {self.id!r} ({self.action}) may not carry packages"
            raise PlanRejected(msg)
        return self

    def to_builtin(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "id": self.id,
            "action": str(self.action.value),
            "label": self.label,
        }
        if self.packages:
            payload["packages"] = list(self.packages)
        if self.codename is not None:
            payload["codename"] = self.codename
        if self.group is not None:
            payload["group"] = self.group
        if self.user is not None:
            payload["user"] = self.user
        if self.optional:
            payload["optional"] = True
        return payload

    @classmethod
    def from_builtin(cls, payload: object) -> ProvisionStep:
        """Rebuild a step from parsed JSON, rejecting anything malformed.

        This is the helper's entry point for untrusted input, so it is strict about
        types before :meth:`validate` gets to look at the values.
        """
        if not isinstance(payload, dict):
            msg = f"step is not an object: {type(payload).__name__}"
            raise PlanRejected(msg)
        try:
            action = Action(str(payload["action"]))
        except KeyError as exc:
            msg = "step has no action"
            raise PlanRejected(msg) from exc
        except ValueError as exc:
            msg = f"unknown action {payload.get('action')!r}"
            raise PlanRejected(msg) from exc

        raw_packages = payload.get("packages", [])
        if not isinstance(raw_packages, list) or not all(
            isinstance(p, str) for p in raw_packages
        ):
            msg = f"step {payload.get('id')!r} has a malformed package list"
            raise PlanRejected(msg)

        return cls(
            id=_opt_text(payload.get("id")) or str(action.value),
            action=action,
            label=_opt_text(payload.get("label")) or str(action.value),
            packages=tuple(raw_packages),
            codename=_opt_text(payload.get("codename")),
            group=_opt_text(payload.get("group")),
            user=_opt_text(payload.get("user")),
            optional=bool(payload.get("optional", False)),
        ).validate()


def _opt_text(value: object) -> str | None:
    return None if value is None else str(value)


@dataclass(frozen=True, slots=True)
class ProvisionPlan:
    """An ordered, validated list of steps, plus how to source the packages."""

    steps: tuple[ProvisionStep, ...] = ()
    offline: bool = False
    usb_kit: str | None = None
    notes: tuple[str, ...] = field(default_factory=tuple)

    def __bool__(self) -> bool:
        return bool(self.steps)

    @property
    def is_empty(self) -> bool:
        """Nothing to do — the GUI skips the polkit prompt entirely."""
        return not self.steps

    def step(self, step_id: str) -> ProvisionStep | None:
        return next((s for s in self.steps if s.id == step_id), None)

    def validate(self) -> Self:
        for step in self.steps:
            step.validate()
        if self.offline and not self.usb_kit:
            msg = "offline plan without a usb_kit path"
            raise PlanRejected(msg)
        return self

    def to_json(self, *, indent: int | None = 2) -> str:
        payload = {
            "steps": [s.to_builtin() for s in self.steps],
            "offline": self.offline,
            "usb_kit": self.usb_kit,
            "notes": list(self.notes),
        }
        return json.dumps(payload, indent=indent)

    @classmethod
    def from_json(cls, text: str) -> Self:
        """Parse and fully validate a plan. Raises PlanRejected on anything odd."""
        try:
            payload = json.loads(text)
        except ValueError as exc:
            msg = f"plan is not valid JSON: {exc}"
            raise PlanRejected(msg) from exc
        if not isinstance(payload, dict):
            msg = "plan is not a JSON object"
            raise PlanRejected(msg)

        raw_steps = payload.get("steps", [])
        if not isinstance(raw_steps, list):
            msg = "plan.steps is not a list"
            raise PlanRejected(msg)

        usb_kit = _opt_text(payload.get("usb_kit"))
        raw_notes = payload.get("notes", [])
        notes = tuple(str(n) for n in raw_notes) if isinstance(raw_notes, list) else ()
        plan = cls(
            steps=tuple(ProvisionStep.from_builtin(s) for s in raw_steps),
            offline=bool(payload.get("offline", False)),
            usb_kit=usb_kit,
            notes=notes,
        )
        return plan.validate()


# --------------------------------------------------------------------------- #
# Plan computation
# --------------------------------------------------------------------------- #


def _needs_i386(report: SystemReport) -> bool:
    check = report.check("i386")
    if check is None:
        return True
    architectures = check.raw.get("foreign_architectures", [])
    if isinstance(architectures, list):
        return "i386" not in architectures
    return True


def _needs_wine(report: SystemReport) -> bool:
    """Wine is needed when absent, or present but older than the floor."""
    check = report.check("wine")
    if check is None:
        return True
    return check.status is not Status.PASS


def _missing_packages(report: SystemReport) -> tuple[str, ...]:
    """The tool packages the support-tools check reported missing."""
    check = report.check("support_tools")
    if check is None:
        return TOOL_PACKAGES
    wanted = check.raw.get("packages_to_install", [])
    if not isinstance(wanted, list):
        return TOOL_PACKAGES
    missing = {str(p) for p in wanted}
    # Keep TOOL_PACKAGES order, and only ever install from our own list.
    return tuple(p for p in TOOL_PACKAGES if p in missing)


def _missing_extras(report: SystemReport) -> tuple[str, ...]:
    check = report.check("support_tools")
    if check is None:
        return EXTRA_PACKAGES
    wanted = check.raw.get("packages_to_install", [])
    if not isinstance(wanted, list):
        return EXTRA_PACKAGES
    missing = {str(p) for p in wanted}
    return tuple(p for p in EXTRA_PACKAGES if p in missing)


def _codename(report: SystemReport) -> str | None:
    check = report.check("os")
    if check is None:
        return None
    value = check.raw.get("codename")
    return None if value is None else str(value)


def _online(report: SystemReport) -> bool:
    check = report.check("network")
    if check is None:
        return False
    status = check.raw.get("status")
    return isinstance(status, int) and 200 <= status < 400


def compute_plan(
    report: SystemReport,
    *,
    usb_kit: str | None = None,
    user: str | None = None,
    groups: frozenset[str] | None = None,
) -> ProvisionPlan:
    """Build the ordered plan for ``report``.

    ``user`` and ``groups`` describe who to add to the ``cdrom`` group; both are
    injected so the computation stays testable off a real machine. Passing
    ``groups`` omits the step when the user is already a member.
    """
    steps: list[ProvisionStep] = []
    notes: list[str] = []

    online = _online(report)
    offline = bool(usb_kit) and not online
    codename = _codename(report)

    if _needs_i386(report):
        steps.append(
            ProvisionStep(
                id="add_i386",
                action=Action.ADD_I386,
                label="Turn on 32-bit program support",
            )
        )

    wine_packages = WINE_PACKAGES
    if _needs_wine(report):
        # The WineHQ repo only makes sense online and only when we know the suite.
        if offline:
            wine_packages = WINE_FALLBACK_PACKAGES
            notes.append(
                "Installing Wine from the USB kit rather than the WineHQ website."
            )
        elif codename is None:
            wine_packages = WINE_FALLBACK_PACKAGES
            notes.append(
                "Couldn't tell which Ubuntu release this is, so setup will use the "
                "version of Wine that comes with your system."
            )
        else:
            steps.append(
                ProvisionStep(
                    id="install_wine_key",
                    action=Action.INSTALL_WINE_KEY,
                    label="Add the WineHQ signing key",
                )
            )
            steps.append(
                ProvisionStep(
                    id="add_wine_sources",
                    action=Action.ADD_WINE_SOURCES,
                    label="Add the WineHQ download location",
                    codename=codename,
                )
            )

    extras_needed = _missing_extras(report)
    tools_needed = _missing_packages(report)

    # Only refresh the package lists if something is actually going to be installed.
    # Otherwise a machine that already has everything would still be handed a
    # two-step plan and asked for a password for no reason.
    if not offline and (_needs_wine(report) or extras_needed or tools_needed):
        steps.append(
            ProvisionStep(
                id="apt_update",
                action=Action.APT_UPDATE,
                label="Refresh the list of available software",
            )
        )

    if _needs_wine(report):
        steps.append(
            ProvisionStep(
                id="install_wine",
                action=Action.APT_INSTALL,
                label="Install Wine, so Linux can run Windows games",
                packages=wine_packages,
            )
        )

    extras = extras_needed
    if extras:
        steps.append(
            ProvisionStep(
                id="install_extras",
                action=Action.APT_INSTALL,
                label="Install the Windows runtime installer",
                packages=extras,
                optional="lutris" in extras and len(extras) == 1,
            )
        )

    tools = tools_needed
    if tools:
        steps.append(
            ProvisionStep(
                id="install_tools",
                action=Action.APT_INSTALL,
                label="Install the disc-copying tools",
                packages=tools,
            )
        )

    if user is not None and (groups is None or "cdrom" not in groups):
        steps.append(
            ProvisionStep(
                id="add_cdrom_group",
                action=Action.ADD_USER_TO_GROUP,
                label="Give you permission to read discs directly",
                group="cdrom",
                user=user,
            )
        )
        notes.append(
            "You'll need to log out and back in once before FlashGames can read "
            "discs at full speed."
        )

    if steps:
        steps.append(
            ProvisionStep(
                id="verify",
                action=Action.VERIFY,
                label="Check everything installed correctly",
            )
        )

    return ProvisionPlan(
        steps=tuple(steps),
        offline=offline,
        usb_kit=usb_kit if offline else None,
        notes=tuple(notes),
    ).validate()


def load_plan(path: Path | str) -> ProvisionPlan:
    """Read and validate a plan from disk (the helper's ``--plan`` argument)."""
    return ProvisionPlan.from_json(Path(path).read_text(encoding="utf-8"))


def plan_summary(plan: ProvisionPlan) -> str:
    """Plain-English preview shown before the password prompt appears."""
    if plan.is_empty:
        return "Everything setup needs is already installed."
    lines = [f"Setup will do {len(plan.steps)} things:"]
    lines.extend(f"  {index}. {s.label}" for index, s in enumerate(plan.steps, 1))
    if plan.offline:
        lines.append("Using the software cache on the USB stick — no internet needed.")
    lines.extend(plan.notes)
    return "\n".join(lines)


def report_to_builtin(report: SystemReport) -> dict[str, Any]:
    """Helper for embedding a report in a support bundle."""
    payload = to_builtin(report)
    assert isinstance(payload, dict)
    return payload
