"""Connectivity check — decides whether the offline USB cache is needed.

A single HEAD request with no payload. Being offline is a warning, never a
blocker: the USB kit exists precisely for that case.
"""

from __future__ import annotations

from typing import Any

from flashgames.core.models import CheckResult, Status
from flashgames.probe.host import Host

__all__ = ["WINEHQ_URL", "check_network"]

WINEHQ_URL = "https://dl.winehq.org/wine-builds/"


def check_network(host: Host, *, usb_kit: str | None = None) -> CheckResult:
    """Reachability of the WineHQ download host."""
    status_code = host.http_head(WINEHQ_URL, timeout=4.0)
    raw: dict[str, Any] = {
        "url": WINEHQ_URL,
        "status": status_code,
        "usb_kit": usb_kit,
    }

    if status_code is not None and 200 <= status_code < 400:
        return CheckResult(
            key="network",
            label="Internet connection",
            status=Status.PASS,
            detail="Connected — setup can download Wine",
            raw=raw,
        )

    if usb_kit:
        return CheckResult(
            key="network",
            label="Internet connection",
            status=Status.PASS,
            detail="Offline, but the USB kit has everything setup needs",
            raw=raw,
        )

    unreachable = "no response" if status_code is None else f"HTTP {status_code}"
    return CheckResult(
        key="network",
        label="Internet connection",
        status=Status.WARN,
        detail=f"Can't reach the Wine download site ({unreachable})",
        raw=raw,
        remediation=(
            "Connect to the internet before running setup, or use a FlashGames USB "
            "kit, which carries everything it needs."
        ),
    )
