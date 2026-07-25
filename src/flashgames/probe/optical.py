"""Optical drive presence and read/write capabilities.

``/proc/sys/dev/cdrom/info`` is the authority on what a drive can do, and it is
column-oriented: one column per drive, aligned with the ``drive name`` row. The
burner UI is gated entirely on the write capabilities parsed here, because plenty
of Latitude E6430 units shipped with a read-only drive.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from flashgames.core.models import CheckResult, Status
from flashgames.probe.host import Host

__all__ = [
    "CDROM_INFO",
    "DriveCapabilities",
    "check_optical",
    "parse_cdrom_info",
    "parse_lsblk_rom",
]

CDROM_INFO = "/proc/sys/dev/cdrom/info"

_WRITE_KEYS = (
    "Can write CD-R",
    "Can write CD-RW",
    "Can write DVD-R",
    "Can write DVD-RAM",
)


@dataclass(frozen=True, slots=True)
class DriveCapabilities:
    """What one optical drive can do, as reported by the kernel."""

    name: str
    can_read_dvd: bool = False
    can_write_cd: bool = False
    can_write_dvd: bool = False
    can_play_audio: bool = False
    reports_media_changed: bool = False
    capabilities: dict[str, bool] = field(default_factory=dict)

    @property
    def device(self) -> str:
        return f"/dev/{self.name}"

    @property
    def can_write(self) -> bool:
        return self.can_write_cd or self.can_write_dvd

    @property
    def summary(self) -> str:
        if self.can_write_dvd:
            return "reads and writes CDs and DVDs"
        if self.can_write_cd:
            return (
                "reads CDs and DVDs, writes CDs"
                if self.can_read_dvd
                else "reads and writes CDs"
            )
        return "reads DVDs and CDs (can't burn)" if self.can_read_dvd else "reads CDs"


def parse_cdrom_info(text: str) -> list[DriveCapabilities]:
    """Parse the column-oriented ``/proc/sys/dev/cdrom/info`` table."""
    rows: dict[str, list[str]] = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, _, values = line.partition(":")
        key = key.strip()
        if not key.startswith(("drive name", "Can ", "Reports ")):
            continue
        rows[key] = values.split()

    names = rows.get("drive name", [])
    drives: list[DriveCapabilities] = []
    for index, name in enumerate(names):
        flags = {
            key: (index < len(values) and values[index] == "1")
            for key, values in rows.items()
            if key != "drive name"
        }
        drives.append(
            DriveCapabilities(
                name=name,
                can_read_dvd=flags.get("Can read DVD", False),
                can_write_cd=flags.get("Can write CD-R", False)
                or flags.get("Can write CD-RW", False),
                can_write_dvd=any(
                    flags.get(key, False)
                    for key in ("Can write DVD-R", "Can write DVD-RAM")
                ),
                can_play_audio=flags.get("Can play audio", False),
                reports_media_changed=flags.get("Reports media changed", False),
                capabilities=flags,
            )
        )
    return drives


def parse_lsblk_rom(payload: Any) -> list[dict[str, Any]]:
    """Every ``TYPE=rom`` node in ``lsblk -J`` output, flattened."""
    found: list[dict[str, Any]] = []

    def walk(nodes: Any) -> None:
        if not isinstance(nodes, list):
            return
        for node in nodes:
            if not isinstance(node, dict):
                continue
            if node.get("type") == "rom":
                found.append(node)
            walk(node.get("children"))

    if isinstance(payload, dict):
        walk(payload.get("blockdevices"))
    else:
        walk(payload)
    return found


def check_optical(host: Host) -> CheckResult:
    """Never a blocker — ISO-only mode is a first-class path (plan 3.2)."""
    drives = parse_cdrom_info(host.read_text(CDROM_INFO) or "")

    lsblk = host.run(
        ["lsblk", "-J", "-o", "NAME,TYPE,RM,RO,SIZE,MODEL,LABEL,MOUNTPOINT"]
    )
    rom_nodes = parse_lsblk_rom(lsblk.json()) if lsblk.ok else []
    device_nodes = host.glob("/dev/sr*")

    models = {
        str(node.get("name", "")): str(node.get("model") or "").strip()
        for node in rom_nodes
    }
    mounted = {
        str(node.get("name", "")): str(node.get("mountpoint") or "")
        for node in rom_nodes
        if node.get("mountpoint")
    }

    raw: dict[str, Any] = {
        "drives": [
            {
                "name": d.name,
                "device": d.device,
                "model": models.get(d.name, ""),
                "can_read_dvd": d.can_read_dvd,
                "can_write_cd": d.can_write_cd,
                "can_write_dvd": d.can_write_dvd,
                "mountpoint": mounted.get(d.name, ""),
                "capabilities": d.capabilities,
            }
            for d in drives
        ],
        "lsblk_rom_count": len(rom_nodes),
        "dev_nodes": device_nodes,
        "any_writer": any(d.can_write for d in drives),
    }

    if not drives and not rom_nodes and not device_nodes:
        return CheckResult(
            key="optical_drive",
            label="Disc drive",
            status=Status.WARN,
            detail="No disc drive found",
            raw=raw,
            remediation=(
                "You can still play games from disc images (.iso) that you or a "
                "friend made. A USB DVD drive costs very little if you want to read "
                "your own discs."
            ),
        )

    if not drives:
        # A device node exists but the kernel table is empty (some USB enclosures).
        return CheckResult(
            key="optical_drive",
            label="Disc drive",
            status=Status.UNKNOWN,
            detail=f"Found {device_nodes[0] if device_nodes else 'a drive'}, "
            "couldn't read its capabilities",
            raw=raw,
            remediation="Reading discs should work; burning will stay switched off.",
        )

    primary = drives[0]
    model = models.get(primary.name, "")
    label = f"{model} — {primary.summary}" if model else primary.summary.capitalize()

    if not primary.can_write:
        return CheckResult(
            key="optical_drive",
            label="Disc drive",
            status=Status.WARN,
            detail=label,
            raw=raw,
            remediation=(
                "This drive can read discs but not burn them, so the Burn feature "
                "will be hidden. Everything else works."
            ),
        )

    return CheckResult(
        key="optical_drive",
        label="Disc drive",
        status=Status.PASS,
        detail=label,
        raw=raw,
    )
