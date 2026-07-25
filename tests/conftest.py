"""Shared fixtures.

Two things make this suite portable: :class:`FixtureHost`, which replays recorded
command output instead of touching the machine, and :func:`write_pe`, which builds
small but genuinely valid PE files so the DRM detectors are tested against real
header parsing rather than a mock.
"""

from __future__ import annotations

import struct
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from flashgames.core.log import reset_for_tests
from flashgames.core.runner import CommandResult
from flashgames.probe.host import DiskUsage

FIXTURES = Path(__file__).parent / "fixtures"

#: Plenty of free space, so storage never accidentally blocks an unrelated test.
_ROOMY_DISK = DiskUsage(
    total=500_000_000_000, used=100_000_000_000, free=400_000_000_000
)


# --------------------------------------------------------------------------- #
# A Host that replays fixtures
# --------------------------------------------------------------------------- #


@dataclass
class FixtureHost:
    """A :class:`~flashgames.probe.host.Host` backed by canned data."""

    system: str = "Linux"
    files: dict[str, str] = field(default_factory=dict)
    commands: dict[tuple[str, ...], CommandResult] = field(default_factory=dict)
    tools: dict[str, str] = field(default_factory=dict)
    usage: DiskUsage | None = field(default_factory=lambda: _ROOMY_DISK)
    globs: dict[str, list[str]] = field(default_factory=dict)
    environ: dict[str, str] = field(default_factory=dict)
    http: dict[str, int | None] = field(default_factory=dict)
    calls: list[tuple[str, ...]] = field(default_factory=list)

    def read_text(self, path: str) -> str | None:
        return self.files.get(path)

    def run(self, argv: Sequence[str], *, timeout: float = 10.0) -> CommandResult:
        key = tuple(argv)
        self.calls.append(key)
        if key in self.commands:
            return self.commands[key]
        return CommandResult(argv=key, returncode=127, not_found=True)

    def which(self, name: str) -> str | None:
        return self.tools.get(name)

    def disk_usage(self, path: str) -> DiskUsage | None:
        return self.usage

    def glob(self, pattern: str) -> list[str]:
        return self.globs.get(pattern, [])

    def env(self, name: str, default: str = "") -> str:
        return self.environ.get(name, default)

    def http_head(self, url: str, *, timeout: float = 3.0) -> int | None:
        return self.http.get(url, 200)

    # -- builders ---------------------------------------------------------- #

    def with_command(
        self, argv: Sequence[str], stdout: str = "", *, returncode: int = 0
    ) -> FixtureHost:
        self.commands[tuple(argv)] = CommandResult(
            argv=tuple(argv), returncode=returncode, stdout=stdout
        )
        return self

    def with_file(self, path: str, text: str) -> FixtureHost:
        self.files[path] = text
        return self

    def with_fixture_file(self, path: str, fixture: str) -> FixtureHost:
        self.files[path] = (FIXTURES / fixture).read_text(encoding="utf-8")
        return self

    def with_fixture_command(self, argv: Sequence[str], fixture: str) -> FixtureHost:
        return self.with_command(argv, (FIXTURES / fixture).read_text(encoding="utf-8"))


@pytest.fixture
def host() -> FixtureHost:
    """A bare Linux host: nothing installed, no files readable."""
    return FixtureHost()


@pytest.fixture
def e6430(host: FixtureHost) -> FixtureHost:
    """The reference machine: Latitude E6430 on Ubuntu 24.04, fully provisioned."""
    host.with_fixture_command(["lscpu", "-J"], "probe/lscpu-e6430.json")
    host.with_fixture_file("/proc/cpuinfo", "probe/cpuinfo-e6430.txt")
    host.with_fixture_file("/proc/meminfo", "probe/meminfo-8gb.txt")
    host.with_fixture_file("/etc/os-release", "probe/os-release-ubuntu-2404.txt")
    host.with_fixture_file("/proc/sys/dev/cdrom/info", "probe/cdrom-info-writer.txt")
    host.with_fixture_command(["lspci", "-nn"], "probe/lspci-e6430.txt")
    host.with_fixture_command(["glxinfo", "-B"], "probe/glxinfo-hd4000.txt")
    host.with_fixture_command(
        ["lsblk", "-J", "-o", "NAME,TYPE,RM,RO,SIZE,MODEL,LABEL,MOUNTPOINT"],
        "probe/lsblk-e6430.json",
    )
    host.with_command(["uname", "-r"], "6.8.0-31-generic\n")
    host.with_command(["uname", "-m"], "x86_64\n")
    host.with_command(["dpkg", "--print-foreign-architectures"], "i386\n")
    host.with_command(["wine", "--version"], "wine-9.0\n")
    host.with_command(["flatpak", "list", "--app", "--columns=application"], "")
    host.globs["/dev/sr*"] = ["/dev/sr0"]
    host.environ.update({"XDG_SESSION_TYPE": "wayland", "XDG_CURRENT_DESKTOP": "GNOME"})
    host.tools.update(
        {
            name: f"/usr/bin/{name}"
            for name in (
                "wine",
                "winetricks",
                "ddrescue",
                "xorriso",
                "wodim",
                "growisofs",
                "udisksctl",
                "glxinfo",
                "cabextract",
                "7z",
                "lutris",
                "bottles",
            )
        }
    )
    return host


# --------------------------------------------------------------------------- #
# Synthetic PE files
# --------------------------------------------------------------------------- #


def build_pe(
    *,
    sections: Sequence[str] = (".text", ".data"),
    imports: Sequence[str] = ("kernel32.dll",),
    payload: bytes = b"",
    machine: int = 0x014C,
    entry_in: str | None = None,
    plus: bool = False,
) -> bytes:
    """Build a minimal but structurally valid PE image.

    Enough of one for :func:`flashgames.disc.pe.read_pe`: a DOS stub, PE
    signature, COFF and optional headers, a real section table and a real import
    directory. ``payload`` is appended inside the first section's raw data so
    marker-string scanning has something to find.
    """
    file_align = 0x200
    section_align = 0x1000

    def align(value: int, to: int) -> int:
        return ((value + to - 1) // to) * to or to

    entry_section = entry_in or next(iter(sections))

    # The import table gets its own trailing section, so its RVA is independent of
    # whatever the caller asked for.
    descriptor_size = 20 * (len(imports) + 1)
    import_names = b"".join(name.encode("ascii") + b"\0" for name in imports)
    name_offsets: list[int] = []
    running = descriptor_size
    for name in imports:
        name_offsets.append(running)
        running += len(name) + 1

    section_names = [*sections, ".idata"]
    bodies = [b"\0" * 16 for _ in sections]
    bodies[0] += payload
    bodies.append(b"\0" * (descriptor_size + len(import_names)))

    opt_size = 240 if plus else 224
    headers_size = 0x80 + 4 + 20 + opt_size + 40 * len(section_names)
    raw_start = align(headers_size, file_align)

    # layout: (name, rva, virtual_size, raw_offset, raw_size)
    layout: list[tuple[str, int, int, int, int]] = []
    offset = raw_start
    rva = section_align
    for name, body in zip(section_names, bodies, strict=True):
        raw_size = align(len(body), file_align)
        layout.append((name, rva, max(len(body), 1), offset, raw_size))
        offset += raw_size
        rva += align(raw_size, section_align)

    idata_rva = layout[-1][1]
    idata = bytearray(bodies[-1])
    for position, name_offset in enumerate(name_offsets):
        # IMAGE_IMPORT_DESCRIPTOR: only the Name RVA field matters to us.
        struct.pack_into("<I", idata, position * 20 + 12, idata_rva + name_offset)
    idata[descriptor_size:] = import_names
    bodies[-1] = bytes(idata)

    entry_rva = next(r for n, r, _vs, _o, _rs in layout if n == entry_section)

    image = bytearray(b"\0" * raw_start)
    image[0:2] = b"MZ"
    struct.pack_into("<I", image, 0x3C, 0x80)
    pe = 0x80
    image[pe : pe + 4] = b"PE\0\0"
    struct.pack_into(
        "<HHIIIHH", image, pe + 4, machine, len(layout), 0, 0, 0, opt_size, 0x0102
    )

    opt = pe + 24
    magic = 0x20B if plus else 0x10B
    struct.pack_into("<H", image, opt, magic)
    struct.pack_into("<I", image, opt + 4, 0x1000)  # SizeOfCode
    struct.pack_into("<I", image, opt + 16, entry_rva)
    dd = opt + (112 if plus else 96)
    struct.pack_into("<I", image, dd - 4, 16)  # NumberOfRvaAndSizes
    struct.pack_into("<I", image, dd + 8, idata_rva)  # DataDirectory[1] = imports
    struct.pack_into("<I", image, dd + 12, len(bodies[-1]))

    table = opt + opt_size
    for index, (name, section_rva, virtual_size, raw_ptr, raw_size) in enumerate(
        layout
    ):
        at = table + index * 40
        image[at : at + 8] = name.encode("ascii")[:8].ljust(8, b"\0")
        struct.pack_into(
            "<IIII", image, at + 8, virtual_size, section_rva, raw_size, raw_ptr
        )

    blob = bytearray(image)
    for (_name, _rva, _vs, raw_ptr, raw_size), body in zip(layout, bodies, strict=True):
        if len(blob) < raw_ptr + raw_size:
            blob.extend(b"\0" * (raw_ptr + raw_size - len(blob)))
        blob[raw_ptr : raw_ptr + len(body)] = body
    return bytes(blob)


def write_pe(path: Path, **kwargs: object) -> Path:
    """Write a synthetic PE to ``path``, creating parent directories."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(build_pe(**kwargs))  # type: ignore[arg-type]
    return path


# --------------------------------------------------------------------------- #


@pytest.fixture(autouse=True)
def isolated_xdg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Redirect every XDG path at a temp dir so no test writes to a real home."""
    for var in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME"):
        monkeypatch.setenv(var, str(tmp_path / var.lower()))
    reset_for_tests()
    yield
    reset_for_tests()
