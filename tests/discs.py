"""Builders for fake disc trees, one per protection scheme.

These are built at test time rather than committed as binary blobs so the PE files
stay readable and regenerable. No real disc is ever needed, in CI or locally.
"""

from __future__ import annotations

from pathlib import Path

from tests.conftest import write_pe

__all__ = [
    "BUILDERS",
    "make_cdcops_disc",
    "make_empty_disc",
    "make_laserlock_disc",
    "make_plain_disc",
    "make_safedisc_disc",
    "make_securom_disc",
    "make_starforce_disc",
    "make_tages_disc",
]

_AUTORUN = """[autorun]
open=Setup.exe
icon=game.ico
label=A Game
"""


def _base(root: Path, *, label: str = "GAMEDISC", autorun: str = _AUTORUN) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "autorun.inf").write_text(autorun, encoding="ascii")
    (root / "game.ico").write_bytes(b"\0" * 128)
    (root / "readme.txt").write_text(f"{label}\nA game.\n", encoding="ascii")
    write_pe(root / "Setup.exe", payload=b"InstallShield setup")
    return root


def make_plain_disc(root: Path) -> Path:
    """No protection at all, and the game checks the volume label."""
    _base(root)
    write_pe(
        root / "Game" / "game.exe",
        sections=(".text", ".rdata", ".data"),
        imports=("kernel32.dll", "user32.dll", "ddraw.dll"),
        # The game compares the CD's volume label, which is the one thing Wine
        # handles fine once the disc is mapped in as a real CD-ROM.
        payload=b"Please insert the GAMEDISC disc\0GAMEDISC\0",
    )
    return root


def make_safedisc_disc(root: Path) -> Path:
    """The full SafeDisc artefact set, plus the stub-beside-.icd structure."""
    _base(root)
    for name in (
        "00000001.TMP",
        "CLCD16.DLL",
        "CLCD32.DLL",
        "CLOKSPL.EXE",
        "DPLAYERX.DLL",
        "drvmgt.dll",
        "secdrv.sys",
    ):
        (root / name).write_bytes(b"\0" * 256)
    # A small loader stub beside the real, encrypted executable.
    write_pe(
        root / "GAME.EXE",
        sections=(".text", ".data"),
        imports=("kernel32.dll",),
        payload=b"BoG_ *90.0&!!  Yy>" + b"\0" * 32 + b"stxt774",
    )
    (root / "GAME.ICD").write_bytes(b"\xff" * (4 * 1024 * 1024))
    return root


def make_securom_disc(root: Path) -> Path:
    """SecuROM: the CMS/SINTF DLLs plus its own PE sections."""
    _base(root)
    for name in ("CMS16.DLL", "CMS_95.DLL", "CMS_NT.DLL", "SINTF32.DLL", "SINTFNT.DLL"):
        (root / name).write_bytes(b"\0" * 256)
    write_pe(
        root / "Game.exe",
        sections=(".text", ".cms_t", ".cms_d"),
        imports=("kernel32.dll", "user32.dll"),
        payload=b"SecuROM protected application",
    )
    return root


def make_starforce_disc(root: Path) -> Path:
    """StarForce: kernel drivers, so hopeless under Wine."""
    _base(root)
    for name in ("protect.dll", "prostart.exe", "sfdrv01.sys", "sfsync02.sys"):
        (root / name).write_bytes(b"\0" * 256)
    write_pe(
        root / "game.exe",
        payload=b"StarForce Protection Technology",
    )
    return root


def make_laserlock_disc(root: Path) -> Path:
    """LaserLock: its own directory of deliberately corrupt sectors."""
    _base(root)
    laserlok = root / "LASERLOK"
    laserlok.mkdir()
    (laserlok / "LASERLOK.IN").write_bytes(b"\0" * 64)
    (laserlok / "LASERLOK.O10").write_bytes(b"\0" * 64)
    (root / "NOMOUSE.SP").write_bytes(b"\0" * 64)
    write_pe(root / "game.exe", payload=b"LASERLOK")
    return root


def make_tages_disc(root: Path) -> Path:
    """TAGES, including the decoy DLL names it scatters about."""
    _base(root)
    for name in ("Tages.dll", "devil.dll", "hurricane.dll"):
        (root / name).write_bytes(b"\0" * 256)
    write_pe(root / "game.exe", payload=b"TAGES protection")
    return root


def make_cdcops_disc(root: Path) -> Path:
    """CD-Cops: user-space, so worth a try under Wine."""
    _base(root)
    (root / "CDCOPS.DLL").write_bytes(b"\0" * 256)
    (root / "GAME.GZ_").write_bytes(b"\0" * 1024)
    write_pe(root / "game.exe", payload=b"CDcops loader")
    return root


def make_empty_disc(root: Path) -> Path:
    """A data disc with nothing recognisable on it: no autorun, no executables."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "DATA").mkdir()
    (root / "DATA" / "blob.bin").write_bytes(b"\0" * 2048)
    return root


#: scheme name -> builder, used by the parametrised detector tests.
BUILDERS = {
    "plain": make_plain_disc,
    "safedisc": make_safedisc_disc,
    "securom": make_securom_disc,
    "starforce": make_starforce_disc,
    "laserlock": make_laserlock_disc,
    "tages": make_tages_disc,
    "cdcops": make_cdcops_disc,
    "empty": make_empty_disc,
}
