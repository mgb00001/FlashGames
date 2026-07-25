"""The whitelist the privileged helper validates a plan against.

This module is the security boundary described in plan section 4.1: *"validates the
plan against a whitelist of allowed actions (never executes arbitrary strings from
the GUI)"*. The unprivileged side proposes a plan; the helper re-validates every
field of it here before running as root, and derives the argv itself rather than
accepting one.

Two rules keep that promise honest:

* A step names an :class:`Action`, never a command. There is no action that takes a
  command, a shell string, a URL or a path to execute.
* Every free-text field is constrained — package names against
  :data:`ALLOWED_PACKAGES`, the apt codename against :data:`CODENAME_RE`, the group
  against :data:`ALLOWED_GROUPS`.

so a compromised or buggy GUI can at worst ask for a different subset of the same
fixed set of operations.
"""

from __future__ import annotations

import re
from enum import StrEnum

__all__ = [
    "ALLOWED_GROUPS",
    "ALLOWED_PACKAGES",
    "CODENAME_RE",
    "WINEHQ_KEYRING",
    "WINEHQ_KEY_URL",
    "WINEHQ_SOURCES",
    "Action",
    "PlanRejected",
    "validate_codename",
    "validate_group",
    "validate_packages",
]


class Action(StrEnum):
    """Everything the helper knows how to do. Nothing else is possible."""

    ADD_I386 = "add_i386"
    INSTALL_WINE_KEY = "install_wine_key"
    ADD_WINE_SOURCES = "add_wine_sources"
    APT_UPDATE = "apt_update"
    APT_INSTALL = "apt_install"
    ADD_USER_TO_GROUP = "add_user_to_group"
    VERIFY = "verify"


class PlanRejected(ValueError):
    """A plan asked for something outside the whitelist. The helper refuses it."""


# --------------------------------------------------------------------------- #
# WineHQ repository constants (plan 4.1 steps 2-3)
# --------------------------------------------------------------------------- #

WINEHQ_KEY_URL = "https://dl.winehq.org/wine-builds/winehq.key"
WINEHQ_KEYRING = "/etc/apt/keyrings/winehq-archive.key"
WINEHQ_SOURCES = "/etc/apt/sources.list.d/winehq.sources"

#: Where the helper records which steps have already completed, so a re-run is a
#: no-op rather than a repeat (plan 4.1: "idempotent per step").
STATE_FILE = "/var/lib/flashgames/state.json"

# --------------------------------------------------------------------------- #
# Field constraints
# --------------------------------------------------------------------------- #

#: An apt suite codename: lowercase letters only. Derived from /etc/os-release by
#: the caller, never hardcoded (plan 4.1 step 3), but still validated here because
#: it is interpolated into a sources file.
CODENAME_RE = re.compile(r"\A[a-z]{3,20}\Z")

#: Groups the helper will add a user to. Anything else — sudo, adm, docker — is a
#: privilege-escalation vector and is refused.
ALLOWED_GROUPS = frozenset({"cdrom", "plugdev"})

#: Every package the plan is allowed to install, from plan 4.1 steps 5-7 and
#: ``probe.software.SUPPORT_TOOLS``. A package may be requested bare or with the
#: ``:i386`` multiarch suffix.
ALLOWED_PACKAGES = frozenset(
    {
        # Wine, from WineHQ or from the distro as the documented fallback
        "winehq-stable",
        "wine",
        "wine32",
        "wine64",
        "wine-stable",
        "winbind",
        # compatibility tooling
        "winetricks",
        "lutris",
        "bottles",
        # imaging and optical media
        "gddrescue",
        "xorriso",
        "wodim",
        "cdrdao",
        "dvd+rw-tools",
        "udisks2",
        # unpacking and diagnostics
        "mesa-utils",
        "cabextract",
        "p7zip-full",
    }
)

_PACKAGE_RE = re.compile(r"\A[a-z0-9][a-z0-9+.-]{1,60}\Z")


def validate_packages(packages: tuple[str, ...]) -> tuple[str, ...]:
    """Return ``packages`` unchanged, or raise :class:`PlanRejected`.

    Accepts ``name`` and ``name:i386``. The base name must be in
    :data:`ALLOWED_PACKAGES` — an unknown package is a rejected plan, not a warning,
    because this runs as root.
    """
    if not packages:
        msg = "apt_install with no packages"
        raise PlanRejected(msg)
    for package in packages:
        base, _, arch = package.partition(":")
        if arch not in ("", "i386", "amd64"):
            msg = f"package {package!r} has an unsupported architecture suffix"
            raise PlanRejected(msg)
        if not _PACKAGE_RE.match(base):
            msg = f"package {package!r} is not a valid package name"
            raise PlanRejected(msg)
        if base not in ALLOWED_PACKAGES:
            msg = f"package {package!r} is not in the allowed set"
            raise PlanRejected(msg)
    return packages


def validate_codename(codename: str | None) -> str:
    """Return a safe apt suite codename, or raise :class:`PlanRejected`."""
    if codename is None:
        msg = "add_wine_sources without a codename"
        raise PlanRejected(msg)
    if not CODENAME_RE.match(codename):
        msg = f"codename {codename!r} is not a plausible apt suite name"
        raise PlanRejected(msg)
    return codename


def validate_group(group: str | None) -> str:
    """Return a group the helper is willing to add a user to."""
    if group is None:
        msg = "add_user_to_group without a group"
        raise PlanRejected(msg)
    if group not in ALLOWED_GROUPS:
        msg = f"group {group!r} is not in the allowed set"
        raise PlanRejected(msg)
    return group


_USER_RE = re.compile(r"\A[a-z_][a-z0-9_-]{0,31}\Z")


def validate_user(user: str | None) -> str:
    """Return a POSIX-safe username, or raise :class:`PlanRejected`."""
    if user is None:
        msg = "add_user_to_group without a user"
        raise PlanRejected(msg)
    if not _USER_RE.match(user):
        msg = f"user {user!r} is not a valid username"
        raise PlanRejected(msg)
    return user
