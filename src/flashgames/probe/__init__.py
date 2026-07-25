"""Feature 1 — the system probe behind ``flashgames doctor``.

Every check is a pure function of a :class:`~flashgames.probe.host.Host`, so the
whole layer runs against recorded fixtures in CI and needs no privileges, no
optical drive, and no Linux kernel.
"""

from __future__ import annotations

from flashgames.probe.report import build_report, run_checks

__all__ = ["build_report", "run_checks"]
