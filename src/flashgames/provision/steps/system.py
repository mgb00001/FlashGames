"""Machine-level steps: 32-bit multiarch, and group membership.

Plan section 4.1 steps 1 and 8.
"""

from __future__ import annotations

from flashgames.provision.actions import validate_group, validate_user
from flashgames.provision.plan import ProvisionStep
from flashgames.provision.steps.base import Context, StepFailed, StepOutcome

__all__ = ["add_i386", "add_user_to_group", "current_groups"]

DPKG = "/usr/bin/dpkg"
USERMOD = "/usr/sbin/usermod"
ID = "/usr/bin/id"


def add_i386(ctx: Context, step: ProvisionStep) -> StepOutcome:
    """Enable the i386 architecture. Almost every disc from this era is 32-bit."""
    existing = ctx.run([DPKG, "--print-foreign-architectures"], timeout=30.0)
    if "i386" in existing.stdout.split():
        return StepOutcome(skipped=True, message="32-bit support was already on")

    ctx.progress(50, "Turning on 32-bit program support…")
    ctx.run_checked(
        [DPKG, "--add-architecture", "i386"],
        timeout=60.0,
        hint=(
            "Ubuntu wouldn't enable 32-bit support. Setup can't continue without it "
            "because these games are 32-bit programs."
        ),
    )
    return StepOutcome(message="32-bit program support is on")


def current_groups(ctx: Context, user: str) -> set[str]:
    """The groups ``user`` currently belongs to, as reported by ``id``."""
    result = ctx.run([ID, "-nG", user], timeout=30.0)
    if not result.ok:
        return set()
    return set(result.stdout.split())


def add_user_to_group(ctx: Context, step: ProvisionStep) -> StepOutcome:
    """Add the user to a group from the whitelist — in practice, ``cdrom``.

    The membership only takes effect at next login, which the caller surfaces
    rather than silently failing later (see CLAUDE.md's gotcha list).
    """
    group = validate_group(step.group)
    user = validate_user(step.user)

    if group in current_groups(ctx, user):
        return StepOutcome(skipped=True, message=f"Already in the {group} group")

    ctx.progress(50, f"Adding you to the {group} group…")
    result = ctx.run([USERMOD, "-aG", group, user], timeout=60.0)
    if not result.ok:
        # Not fatal: udisks2 mounts discs without this, it only gates raw reads.
        msg = f"could not add {user} to {group}"
        raise StepFailed(
            msg,
            hint=(
                "FlashGames will still work — this only speeds up reading discs "
                "directly. You can add yourself to the 'cdrom' group later."
            ),
        )
    return StepOutcome(
        message=f"Added you to {group} — this takes effect next time you log in"
    )
