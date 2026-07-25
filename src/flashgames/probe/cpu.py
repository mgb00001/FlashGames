"""CPU model, core count, architecture and the flags Wine needs."""

from __future__ import annotations

import re
from typing import Any

from flashgames.core.models import MINIMUM, CheckResult, Status
from flashgames.probe.host import Host

__all__ = ["check_cpu", "parse_cpuinfo", "parse_lscpu_json"]

REQUIRED_FLAGS = ("lm", "sse2")


def parse_lscpu_json(payload: Any) -> dict[str, str]:
    """Flatten ``lscpu -J`` into ``{"Architecture": "x86_64", ...}``.

    Handles both the flat form and the newer nested ``children`` form, and strips
    the trailing colon lscpu puts on every field name.
    """
    fields: dict[str, str] = {}

    def walk(entries: Any) -> None:
        if not isinstance(entries, list):
            return
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            field = entry.get("field")
            if isinstance(field, str):
                fields[field.rstrip(":").strip()] = str(entry.get("data", "")).strip()
            walk(entry.get("children"))

    if isinstance(payload, dict):
        walk(payload.get("lscpu"))
    else:
        walk(payload)
    return fields


def parse_cpuinfo(text: str) -> dict[str, str]:
    """First processor block of ``/proc/cpuinfo`` as a dict, plus a core count."""
    values: dict[str, str] = {}
    processors = 0
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        key = key.strip()
        value = value.strip()
        if key == "processor":
            processors += 1
        if key not in values:
            values[key] = value
    values["_processors"] = str(processors)
    return values


def _cores_from(fields: dict[str, str], cpuinfo: dict[str, str]) -> int:
    for key in ("CPU(s)", "CPU(s):"):
        raw = fields.get(key, "")
        if raw.isdigit():
            return int(raw)
    processors = cpuinfo.get("_processors", "0")
    return int(processors) if processors.isdigit() else 0


def check_cpu(host: Host) -> CheckResult:
    """Report the processor, and fail on anything that is not 64-bit x86."""
    lscpu = host.run(["lscpu", "-J"])
    fields = parse_lscpu_json(lscpu.json()) if lscpu.ok else {}
    cpuinfo = parse_cpuinfo(host.read_text("/proc/cpuinfo") or "")

    arch = fields.get("Architecture") or _fallback_arch(host)
    model = fields.get("Model name") or cpuinfo.get("model name") or "Unknown processor"
    model = re.sub(r"\s+", " ", model).strip()
    cores = _cores_from(fields, cpuinfo)
    flags = set((fields.get("Flags") or cpuinfo.get("flags") or "").split())
    missing = [f for f in REQUIRED_FLAGS if flags and f not in flags]

    raw: dict[str, Any] = {
        "arch": arch,
        "model": model,
        "cores": cores,
        "vendor": fields.get("Vendor ID") or cpuinfo.get("vendor_id", ""),
        "missing_flags": missing,
        "source": "lscpu"
        if fields
        else ("cpuinfo" if cpuinfo.get("flags") else "platform"),
    }

    if arch not in ("x86_64", "amd64"):
        return CheckResult(
            key="cpu",
            label="Processor",
            status=Status.FAIL,
            detail=f"{model} ({arch or 'unknown architecture'})",
            raw=raw,
            remediation=(
                "FlashGames needs a 64-bit Intel or AMD processor. Windows games "
                "from this era can't run on this machine's architecture."
            ),
            blocks_install=True,
        )

    if missing:
        return CheckResult(
            key="cpu",
            label="Processor",
            status=Status.WARN,
            detail=f"{model} — {cores} cores, missing {', '.join(missing)}",
            raw=raw,
            remediation="Some older games rely on these instructions and may crash.",
        )

    if cores and cores < MINIMUM.cpu_cores:
        return CheckResult(
            key="cpu",
            label="Processor",
            status=Status.WARN,
            detail=f"{model} — {cores} core{'s' if cores != 1 else ''}",
            raw=raw,
            remediation=(
                "Games will run, but installing and copying discs will be slow."
            ),
        )

    if not cores:
        # 64-bit is confirmed, but neither lscpu nor /proc/cpuinfo answered, so
        # don't claim a pass we haven't measured.
        return CheckResult(
            key="cpu",
            label="Processor",
            status=Status.UNKNOWN,
            detail=f"{model} — couldn't read the core count",
            raw=raw,
        )

    return CheckResult(
        key="cpu",
        label="Processor",
        status=Status.PASS,
        detail=f"{model} — {cores} cores",
        raw=raw,
    )


def _fallback_arch(host: Host) -> str:
    machine = host.run(["uname", "-m"])
    if machine.ok:
        return machine.stdout.strip()
    return ""
