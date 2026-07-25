"""Probe layer: recorded fixture output in, CheckResult verdicts out."""

from __future__ import annotations

import pytest

from flashgames.core.models import Status, Verdict
from flashgames.probe.cpu import check_cpu, parse_cpuinfo, parse_lscpu_json
from flashgames.probe.gpu import check_gpu, parse_glxinfo, parse_lspci_vga
from flashgames.probe.memory import check_memory, parse_meminfo
from flashgames.probe.network import WINEHQ_URL, check_network
from flashgames.probe.optical import check_optical, parse_cdrom_info, parse_lsblk_rom
from flashgames.probe.os_info import (
    check_os,
    check_session,
    parse_os_release,
    ubuntu_codename,
)
from flashgames.probe.report import build_report, summarise
from flashgames.probe.software import (
    check_i386,
    check_support_tools,
    check_wine,
    parse_wine_version,
)
from flashgames.probe.storage import check_storage
from tests.conftest import FIXTURES, FixtureHost

# --------------------------------------------------------------------------- #
# CPU
# --------------------------------------------------------------------------- #


def test_lscpu_json_flattens_nested_children() -> None:
    import json

    payload = json.loads((FIXTURES / "probe/lscpu-e6430.json").read_text())
    fields = parse_lscpu_json(payload)

    assert fields["Architecture"] == "x86_64"
    assert fields["CPU(s)"] == "4"
    # Model name lives two levels down, under Vendor ID.
    assert "i5-3320M" in fields["Model name"]
    assert "lm" in fields["Flags"].split()


def test_cpuinfo_counts_processors() -> None:
    text = (FIXTURES / "probe/cpuinfo-e6430.txt").read_text()
    values = parse_cpuinfo(text)

    assert values["_processors"] == "4"
    assert values["vendor_id"] == "GenuineIntel"


def test_cpu_passes_on_reference_machine(e6430: FixtureHost) -> None:
    result = check_cpu(e6430)

    assert result.status is Status.PASS
    assert "i5-3320M" in result.detail
    assert result.raw["cores"] == 4
    assert not result.blocks_install


def test_cpu_blocks_on_non_x86(host: FixtureHost) -> None:
    host.with_command(["uname", "-m"], "aarch64\n")

    result = check_cpu(host)

    assert result.status is Status.FAIL
    assert result.blocks_install
    assert result.remediation is not None


def test_cpu_unknown_when_core_count_unreadable(host: FixtureHost) -> None:
    host.with_command(["uname", "-m"], "x86_64\n")

    result = check_cpu(host)

    # 64-bit is confirmed but nothing reported cores, so this must not claim PASS.
    assert result.status is Status.UNKNOWN


def test_cpu_warns_on_single_core(host: FixtureHost) -> None:
    host.with_command(["uname", "-m"], "x86_64\n")
    host.with_file("/proc/cpuinfo", "processor\t: 0\nmodel name\t: Ancient CPU\n")

    result = check_cpu(host)

    assert result.status is Status.WARN


# --------------------------------------------------------------------------- #
# Memory
# --------------------------------------------------------------------------- #


def test_meminfo_parses_kilobytes() -> None:
    values = parse_meminfo((FIXTURES / "probe/meminfo-8gb.txt").read_text())

    assert values["MemTotal"] == 8_035_692
    assert values["MemAvailable"] == 6_519_880


def test_memory_passes_at_8gb(e6430: FixtureHost) -> None:
    result = check_memory(e6430)

    assert result.status is Status.PASS
    assert "7.7 GB" in result.detail


def test_memory_warns_at_4gb(host: FixtureHost) -> None:
    host.with_file("/proc/meminfo", "MemTotal: 4030000 kB\nMemAvailable: 2000000 kB\n")

    result = check_memory(host)

    assert result.status is Status.WARN
    assert not result.blocks_install


def test_memory_blocks_at_2gb(host: FixtureHost) -> None:
    host.with_file("/proc/meminfo", "MemTotal: 2010000 kB\nMemAvailable: 900000 kB\n")

    result = check_memory(host)

    assert result.status is Status.FAIL
    assert result.blocks_install


def test_memory_unknown_without_meminfo(host: FixtureHost) -> None:
    assert check_memory(host).status is Status.UNKNOWN


# --------------------------------------------------------------------------- #
# GPU
# --------------------------------------------------------------------------- #


def test_lspci_picks_display_controllers_only() -> None:
    adapters = parse_lspci_vga((FIXTURES / "probe/lspci-e6430.txt").read_text())

    assert len(adapters) == 1
    assert "Graphics Controller" in adapters[0]


def test_glxinfo_reads_both_profile_versions() -> None:
    gl = parse_glxinfo((FIXTURES / "probe/glxinfo-hd4000.txt").read_text())

    assert gl["renderer"] == "Mesa Intel(R) HD Graphics 4000 (IVB GT2)"
    assert gl["core_version"].startswith("4.2")
    assert gl["version"].startswith("3.3")


def test_gpu_passes_on_hd4000(e6430: FixtureHost) -> None:
    result = check_gpu(e6430)

    # The core profile reports 4.2, comfortably past the recommended 3.3.
    assert result.status is Status.PASS
    assert result.raw["opengl_version"] == [4, 2]


def test_gpu_unknown_without_glxinfo(host: FixtureHost) -> None:
    host.with_fixture_command(["lspci", "-nn"], "probe/lspci-e6430.txt")

    result = check_gpu(host)

    # mesa-utils missing is a provisioning gap, not a hardware failure.
    assert result.status is Status.UNKNOWN
    assert not result.blocks_install


def test_gpu_blocks_below_minimum_opengl(host: FixtureHost) -> None:
    host.with_command(["glxinfo", "-B"], "OpenGL version string: 1.4 (Legacy) Mesa\n")

    result = check_gpu(host)

    assert result.status is Status.FAIL
    assert result.blocks_install


# --------------------------------------------------------------------------- #
# OS
# --------------------------------------------------------------------------- #


def test_os_release_strips_quotes() -> None:
    values = parse_os_release(
        (FIXTURES / "probe/os-release-ubuntu-2404.txt").read_text()
    )

    assert values["ID"] == "ubuntu"
    assert values["PRETTY_NAME"] == "Ubuntu 24.04.1 LTS"


def test_codename_prefers_ubuntu_codename() -> None:
    # Mint sets its own VERSION_CODENAME, but WineHQ publishes against Ubuntu's.
    mint = {"ID": "linuxmint", "VERSION_CODENAME": "wilma", "UBUNTU_CODENAME": "noble"}

    assert ubuntu_codename(mint) == "noble"


def test_os_passes_on_supported_ubuntu(e6430: FixtureHost) -> None:
    result = check_os(e6430)

    assert result.status is Status.PASS
    assert result.raw["codename"] == "noble"


def test_os_blocks_off_linux(host: FixtureHost) -> None:
    host.system = "Windows"

    result = check_os(host)

    assert result.status is Status.FAIL
    assert result.blocks_install


def test_os_warns_on_debian_derivative(host: FixtureHost) -> None:
    host.with_file("/etc/os-release", 'ID=linuxmint\nID_LIKE=ubuntu\nVERSION_ID="22"\n')

    result = check_os(host)

    assert result.status is Status.WARN
    assert not result.blocks_install


def test_session_flags_wayland(e6430: FixtureHost) -> None:
    result = check_session(e6430)

    assert result.status is Status.PASS
    assert result.detail == "Wayland"
    # Wayland passes but still carries the fullscreen advice.
    assert result.remediation is not None


# --------------------------------------------------------------------------- #
# Optical
# --------------------------------------------------------------------------- #


def test_cdrom_info_reads_write_capability() -> None:
    drives = parse_cdrom_info((FIXTURES / "probe/cdrom-info-writer.txt").read_text())

    assert len(drives) == 1
    assert drives[0].name == "sr0"
    assert drives[0].device == "/dev/sr0"
    assert drives[0].can_read_dvd
    assert drives[0].can_write_cd
    assert drives[0].can_write_dvd


def test_cdrom_info_readonly_drive() -> None:
    drives = parse_cdrom_info((FIXTURES / "probe/cdrom-info-readonly.txt").read_text())

    assert not drives[0].can_write
    assert drives[0].can_read_dvd


def test_cdrom_info_columns_align_per_drive() -> None:
    """The file is column-oriented; column 2 must not leak into drive 1."""
    drives = parse_cdrom_info(
        (FIXTURES / "probe/cdrom-info-two-drives.txt").read_text()
    )

    assert [d.name for d in drives] == ["sr1", "sr0"]
    assert not drives[0].can_write  # sr1 is read-only
    assert drives[1].can_write_dvd  # sr0 is the writer


def test_lsblk_finds_rom_nodes() -> None:
    import json

    payload = json.loads((FIXTURES / "probe/lsblk-e6430.json").read_text())
    roms = parse_lsblk_rom(payload)

    assert len(roms) == 1
    assert roms[0]["name"] == "sr0"
    assert roms[0]["mountpoint"] == "/media/tester/GAMEDISC"


def test_optical_passes_with_a_writer(e6430: FixtureHost) -> None:
    result = check_optical(e6430)

    assert result.status is Status.PASS
    assert "GU70N" in result.detail
    assert result.raw["any_writer"] is True


def test_optical_warns_with_no_drive_but_never_blocks(host: FixtureHost) -> None:
    result = check_optical(host)

    assert result.status is Status.WARN
    # ISO-only mode is a first-class path, so a missing drive can't be a blocker.
    assert not result.blocks_install


def test_optical_warns_on_readonly_drive(e6430: FixtureHost) -> None:
    e6430.with_fixture_file("/proc/sys/dev/cdrom/info", "probe/cdrom-info-readonly.txt")

    result = check_optical(e6430)

    assert result.status is Status.WARN
    assert result.raw["any_writer"] is False


# --------------------------------------------------------------------------- #
# Storage, software, network
# --------------------------------------------------------------------------- #


def test_storage_passes_with_plenty_free(e6430: FixtureHost) -> None:
    assert check_storage(e6430).status is Status.PASS


def test_storage_blocks_when_nearly_full(host: FixtureHost) -> None:
    from flashgames.probe.host import DiskUsage

    host.usage = DiskUsage(
        total=200_000_000_000, used=195_000_000_000, free=5_000_000_000
    )

    result = check_storage(host)

    assert result.status is Status.FAIL
    assert result.blocks_install


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("wine-9.0", (9, 0)),
        ("wine-10.0-rc2", (10, 0)),
        ("wine-8.0.2 (Staging)", (8, 0)),
        ("not a version", None),
    ],
)
def test_wine_version_parsing(text: str, expected: tuple[int, int] | None) -> None:
    assert parse_wine_version(text) == expected


def test_wine_passes_when_current(e6430: FixtureHost) -> None:
    result = check_wine(e6430)

    assert result.status is Status.PASS
    assert result.raw["version"] == [9, 0]


def test_wine_warns_when_missing_but_never_blocks(host: FixtureHost) -> None:
    result = check_wine(host)

    assert result.status is Status.WARN
    # A missing Wine is exactly what the setup step exists to fix.
    assert not result.blocks_install


def test_wine_warns_when_too_old(e6430: FixtureHost) -> None:
    e6430.with_command(["wine", "--version"], "wine-6.0\n")

    assert check_wine(e6430).status is Status.WARN


def test_support_tools_reports_what_is_missing(host: FixtureHost) -> None:
    host.tools["winetricks"] = "/usr/bin/winetricks"

    result = check_support_tools(host)

    assert result.status is Status.WARN
    assert "ddrescue" in result.raw["missing_required"]
    assert "gddrescue" in result.raw["packages_to_install"]


def test_support_tools_passes_when_essentials_present(e6430: FixtureHost) -> None:
    result = check_support_tools(e6430)

    assert result.status is Status.PASS
    assert result.raw["missing_required"] == []


def test_i386_detected(e6430: FixtureHost) -> None:
    assert check_i386(e6430).status is Status.PASS


def test_i386_warns_when_not_enabled(host: FixtureHost) -> None:
    host.with_command(["dpkg", "--print-foreign-architectures"], "\n")

    assert check_i386(host).status is Status.WARN


def test_network_offline_is_only_a_warning(host: FixtureHost) -> None:
    host.http[WINEHQ_URL] = None

    result = check_network(host)

    assert result.status is Status.WARN
    assert not result.blocks_install


def test_network_offline_passes_with_usb_kit(host: FixtureHost) -> None:
    host.http[WINEHQ_URL] = None

    result = check_network(host, usb_kit="/media/tester/FLASHGAMES")

    assert result.status is Status.PASS


# --------------------------------------------------------------------------- #
# Report aggregation
# --------------------------------------------------------------------------- #


def test_report_on_reference_machine_is_ready(e6430: FixtureHost) -> None:
    report = build_report(e6430)

    assert report.verdict is Verdict.READY
    assert report.blockers == ()
    assert {c.key for c in report.checks} >= {
        "os",
        "cpu",
        "ram",
        "gpu",
        "free_space",
        "optical_drive",
        "session",
        "i386",
        "wine",
        "support_tools",
        "network",
    }


def test_report_blocked_by_os_off_linux(host: FixtureHost) -> None:
    host.system = "Windows"

    report = build_report(host)

    assert report.verdict is Verdict.BLOCKED
    # The bare host reports no architecture either, so cpu blocks alongside os.
    assert "os" in {c.key for c in report.blockers}
    assert "operating system" in summarise(report)


def test_report_warns_on_unprovisioned_ubuntu(e6430: FixtureHost) -> None:
    e6430.tools.clear()
    e6430.commands.pop(("wine", "--version"), None)
    e6430.with_command(["dpkg", "--print-foreign-architectures"], "\n")

    report = build_report(e6430)

    assert report.verdict is Verdict.READY_WITH_WARNINGS
    assert report.blockers == ()


def test_report_serialises_to_json(e6430: FixtureHost) -> None:
    import json

    payload = json.loads(build_report(e6430).to_json())

    assert payload["verdict"] == "ready"
    assert payload["checks"][0]["key"] == "os"
    assert payload["checks"][0]["status"] == "pass"


def test_a_crashing_probe_degrades_to_unknown(host: FixtureHost) -> None:
    def exploding_check(_host: object) -> None:
        raise RuntimeError("drive caught fire")

    report = build_report(host, checks=(exploding_check,))  # type: ignore[arg-type]

    assert len(report.checks) == 1
    assert report.checks[0].status is Status.UNKNOWN
    assert report.verdict is Verdict.READY_WITH_WARNINGS
