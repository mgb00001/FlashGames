"""Post-install verification — plan section 4.1 step 9.

Re-runs the relevant probes inside the helper and reports what actually landed, so
setup finishes with a fact rather than an assumption. A verification miss is a WARN,
never a hard failure: the packages may be installed and merely need a re-login, and
telling somebody setup failed when it worked is its own bug.
"""

from __future__ import annotations

import shutil

from flashgames.provision.plan import ProvisionStep
from flashgames.provision.steps.base import Context, StepOutcome

__all__ = ["verify"]

DPKG = "/usr/bin/dpkg"

#: (binary, plain-English name) pairs worth confirming after an install.
EXPECTED: tuple[tuple[str, str], ...] = (
    ("wine", "Wine"),
    ("winetricks", "the runtime installer"),
    ("ddrescue", "the disc copier"),
    ("xorriso", "the disc image tool"),
)


def verify(ctx: Context, step: ProvisionStep) -> StepOutcome:
    """Confirm the tools setup installed are now on PATH and i386 is enabled."""
    ctx.progress(50, "Checking everything installed correctly…")

    found: list[str] = []
    missing: list[str] = []
    for binary, friendly in EXPECTED:
        if ctx.dry_run or shutil.which(binary) is not None:
            found.append(binary)
        else:
            missing.append(friendly)

    architectures = ctx.run([DPKG, "--print-foreign-architectures"], timeout=30.0)
    has_i386 = ctx.dry_run or "i386" in architectures.stdout.split()
    if not has_i386:
        missing.append("32-bit support")

    if missing:
        return StepOutcome(
            message=(
                "Setup finished, but couldn't confirm "
                + ", ".join(missing)
                + ". Try running the health check."
            )
        )
    return StepOutcome(message=f"Confirmed {len(found)} tools are ready to use")
