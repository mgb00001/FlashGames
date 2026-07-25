"""Free space on the install target.

Wine prefixes are 400–700 MB each before a game goes in, and a ripped ISO is up to
8 GB, so this check is against the filesystem that actually holds
``~/.local/share/flashgames``.
"""

from __future__ import annotations

from typing import Any

from flashgames.core.models import MINIMUM, RECOMMENDED, CheckResult, Status
from flashgames.core.paths import paths
from flashgames.probe.host import Host

__all__ = ["check_storage"]


def check_storage(host: Host) -> CheckResult:
    """Fail below the minimum free space; warn below recommended."""
    install_root = paths().data_dir
    usage = host.disk_usage(str(install_root))

    raw: dict[str, Any] = {
        "install_root": str(install_root),
        "minimum_gb": MINIMUM.free_disk_gb,
        "recommended_gb": RECOMMENDED.free_disk_gb,
    }

    if usage is None:
        return CheckResult(
            key="free_space",
            label="Free space",
            status=Status.UNKNOWN,
            detail="Couldn't measure free space in your Home folder",
            raw=raw,
        )

    free_gb = usage.free_gb
    raw.update(
        {
            "free_bytes": usage.free,
            "total_bytes": usage.total,
            "free_gb": round(free_gb, 1),
        }
    )
    pretty = f"{free_gb:.0f} GB free in your Home folder"

    if free_gb < MINIMUM.free_disk_gb:
        shortfall = MINIMUM.free_disk_gb - free_gb
        return CheckResult(
            key="free_space",
            label="Free space",
            status=Status.FAIL,
            detail=pretty,
            raw=raw,
            remediation=(
                f"Free up about {shortfall:.0f} GB in your Home folder. Each game "
                "needs roughly 1–2 GB, and a disc copy can be up to 8 GB."
            ),
            blocks_install=True,
        )

    if free_gb < RECOMMENDED.free_disk_gb:
        return CheckResult(
            key="free_space",
            label="Free space",
            status=Status.WARN,
            detail=pretty,
            raw=raw,
            remediation=(
                "Enough for a few games. Copying discs to your hard drive will fill "
                "this up quickly."
            ),
        )

    return CheckResult(
        key="free_space", label="Free space", status=Status.PASS, detail=pretty, raw=raw
    )
