"""Installed and available RAM, from ``/proc/meminfo``."""

from __future__ import annotations

from typing import Any

from flashgames.core.models import MINIMUM, RECOMMENDED, CheckResult, Status
from flashgames.probe.host import Host

__all__ = ["check_memory", "parse_meminfo"]


def parse_meminfo(text: str) -> dict[str, int]:
    """``/proc/meminfo`` into ``{"MemTotal": kilobytes, ...}``."""
    values: dict[str, int] = {}
    for line in text.splitlines():
        key, _, rest = line.partition(":")
        parts = rest.split()
        if not parts or not parts[0].isdigit():
            continue
        amount = int(parts[0])
        if len(parts) > 1 and parts[1].lower() == "mb":
            amount *= 1024
        values[key.strip()] = amount
    return values


def _mb(kilobytes: int) -> int:
    return kilobytes // 1024


def check_memory(host: Host) -> CheckResult:
    """Fail below the minimum; warn between minimum and recommended."""
    meminfo = parse_meminfo(host.read_text("/proc/meminfo") or "")
    total_mb = _mb(meminfo.get("MemTotal", 0))
    available_mb = _mb(meminfo.get("MemAvailable", meminfo.get("MemFree", 0)))

    raw: dict[str, Any] = {
        "total_mb": total_mb,
        "available_mb": available_mb,
        "minimum_mb": MINIMUM.ram_mb,
        "recommended_mb": RECOMMENDED.ram_mb,
    }

    if total_mb == 0:
        return CheckResult(
            key="ram",
            label="Memory",
            status=Status.UNKNOWN,
            detail="Couldn't read how much memory this machine has",
            raw=raw,
        )

    pretty = f"{total_mb / 1024:.1f} GB installed"

    if total_mb < MINIMUM.ram_mb:
        return CheckResult(
            key="ram",
            label="Memory",
            status=Status.FAIL,
            detail=pretty,
            raw=raw,
            remediation=(
                f"FlashGames needs about {MINIMUM.ram_mb / 1024:.0f} GB of memory. "
                "Adding a memory module is the cheapest upgrade for this machine."
            ),
            blocks_install=True,
        )

    if total_mb < RECOMMENDED.ram_mb:
        return CheckResult(
            key="ram",
            label="Memory",
            status=Status.WARN,
            detail=pretty,
            raw=raw,
            remediation="Enough to play. Close your web browser before long installs.",
        )

    return CheckResult(
        key="ram", label="Memory", status=Status.PASS, detail=pretty, raw=raw
    )
