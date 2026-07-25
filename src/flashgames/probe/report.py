"""Aggregate every check into a SystemReport.

Ordering here is the ordering the Health Check page shows, so it reads top-down
from "is this machine capable" to "is the software in place".
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Sequence

from flashgames import __version__
from flashgames.core.log import get_logger
from flashgames.core.models import CheckResult, Status, SystemReport, Verdict
from flashgames.probe.cpu import check_cpu
from flashgames.probe.gpu import check_gpu
from flashgames.probe.host import Host, default_host
from flashgames.probe.memory import check_memory
from flashgames.probe.network import check_network
from flashgames.probe.optical import check_optical
from flashgames.probe.os_info import check_os, check_session
from flashgames.probe.software import check_i386, check_support_tools, check_wine
from flashgames.probe.storage import check_storage

__all__ = ["CHECKS", "build_report", "run_checks", "summarise"]

log = get_logger(__name__)

CheckFn = Callable[[Host], CheckResult]

#: Every check, in display order.
CHECKS: tuple[CheckFn, ...] = (
    check_os,
    check_cpu,
    check_memory,
    check_gpu,
    check_storage,
    check_optical,
    check_session,
    check_i386,
    check_wine,
    check_support_tools,
    check_network,
)


def _safe(fn: CheckFn, host: Host) -> CheckResult:
    """A crashing probe degrades to UNKNOWN rather than taking the app down."""
    try:
        return fn(host)
    except Exception as exc:
        key = getattr(fn, "__name__", "check").removeprefix("check_")
        log.exception("probe %s failed", key)
        return CheckResult(
            key=key,
            label=key.replace("_", " ").capitalize(),
            status=Status.UNKNOWN,
            detail="This check couldn't run",
            raw={"error": f"{type(exc).__name__}: {exc}"},
        )


def run_checks(
    host: Host | None = None,
    *,
    checks: Sequence[CheckFn] = CHECKS,
    usb_kit: str | None = None,
) -> tuple[CheckResult, ...]:
    """Run every check against ``host`` (the real machine by default)."""
    target = host if host is not None else default_host()
    results: list[CheckResult] = []
    for fn in checks:
        if fn is check_network and usb_kit is not None:
            results.append(_safe(lambda h: check_network(h, usb_kit=usb_kit), target))
        else:
            results.append(_safe(fn, target))
    return tuple(results)


def build_report(
    host: Host | None = None,
    *,
    checks: Sequence[CheckFn] = CHECKS,
    usb_kit: str | None = None,
    now: dt.datetime | None = None,
) -> SystemReport:
    """Run every check and wrap the results in a verdict."""
    results = run_checks(host, checks=checks, usb_kit=usb_kit)
    timestamp = (now or dt.datetime.now(tz=dt.UTC)).replace(microsecond=0)
    return SystemReport.from_checks(
        results,
        generated_at=timestamp.isoformat(),
        app_version=__version__,
    )


def summarise(report: SystemReport) -> str:
    """One-line, plain-English summary for the CLI and the headline card."""
    if report.verdict is Verdict.BLOCKED:
        blockers = ", ".join(c.label.lower() for c in report.blockers)
        return f"{report.verdict.headline} Blocked by: {blockers}."
    if report.verdict is Verdict.READY_WITH_WARNINGS:
        count = len(report.warnings)
        noun = "thing" if count == 1 else "things"
        if count == 0:
            return f"{report.verdict.headline} Some checks couldn't be measured."
        return f"{report.verdict.headline} {count} {noun} worth a look."
    return report.verdict.headline
