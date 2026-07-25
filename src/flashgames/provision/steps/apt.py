"""The apt-facing steps: the WineHQ repository, and installing packages.

Plan section 4.1 steps 2-7. Each step checks whether it is already satisfied and
returns a skipped outcome instead of repeating work, so re-running setup after a
dropped Wi-Fi connection costs seconds rather than minutes.
"""

from __future__ import annotations

from pathlib import Path

from flashgames.core.log import get_logger
from flashgames.provision.actions import (
    WINEHQ_KEY_URL,
    WINEHQ_KEYRING,
    WINEHQ_SOURCES,
    validate_codename,
    validate_packages,
)
from flashgames.provision.plan import ProvisionStep
from flashgames.provision.steps.base import Context, StepFailed, StepOutcome

__all__ = [
    "USB_SOURCES",
    "add_wine_sources",
    "apt_install",
    "apt_update",
    "install_wine_key",
    "installed_packages",
    "sources_content",
]

log = get_logger(__name__)

#: The deb822 source pointing at the USB kit's offline package cache.
USB_SOURCES = "/etc/apt/sources.list.d/flashgames-usb.sources"

APT_GET = "/usr/bin/apt-get"


def sources_content(codename: str) -> str:
    """The deb822 stanza for WineHQ's Ubuntu repository.

    The codename comes from ``/etc/os-release`` (plan 4.1 step 3 is explicit that
    ``noble`` must not be hardcoded) and is validated before it lands here.
    """
    return (
        "# Written by FlashGames. Safe to delete; setup will recreate it.\n"
        "Types: deb\n"
        "URIs: https://dl.winehq.org/wine-builds/ubuntu/\n"
        f"Suites: {codename}\n"
        "Components: main\n"
        "Architectures: amd64 i386\n"
        f"Signed-By: {WINEHQ_KEYRING}\n"
    )


def usb_sources_content(packages_dir: Path) -> str:
    """A trusted local file: repository for the offline USB cache (plan 4.1)."""
    return (
        "# Written by FlashGames for offline setup from a USB kit.\n"
        "Types: deb\n"
        f"URIs: file:{packages_dir}\n"
        "Suites: ./\n"
        "Trusted: yes\n"
    )


def install_wine_key(ctx: Context, step: ProvisionStep) -> StepOutcome:
    """Fetch the WineHQ signing key into /etc/apt/keyrings.

    The key is binary, so presence is judged on size — never by reading it.
    """
    keyring = Path(WINEHQ_KEYRING)
    if ctx.file_size(keyring) > 0:
        return StepOutcome(skipped=True, message="Signing key already installed")
    ctx.progress(20, "Fetching the WineHQ signing key…")
    ctx.download(WINEHQ_KEY_URL, keyring)
    return StepOutcome(message="Signing key installed")


def add_wine_sources(ctx: Context, step: ProvisionStep) -> StepOutcome:
    """Write the deb822 sources file for the detected Ubuntu suite."""
    codename = validate_codename(step.codename)
    target = Path(WINEHQ_SOURCES)
    wanted = sources_content(codename)
    if ctx.read_file(target) == wanted:
        return StepOutcome(skipped=True, message="Download location already set up")
    ctx.write_file(target, wanted)
    return StepOutcome(message=f"Using the WineHQ packages for {codename}")


def apt_update(ctx: Context, step: ProvisionStep) -> StepOutcome:
    """Refresh the package lists.

    A partial failure is tolerated: one unreachable third-party repository on the
    user's machine should not stop us installing from the ones that do work. The
    install step reports honestly if the package still cannot be found.
    """
    ctx.progress(10, "Refreshing the list of available software…")
    result = ctx.run(
        [APT_GET, "update"],
        timeout=300.0,
        on_line=lambda line: _update_progress(ctx, line),
    )
    if not result.ok:
        log.warning("apt-get update exited %s", result.returncode)
        return StepOutcome(
            message="Some download locations didn't respond; carrying on with the rest"
        )
    return StepOutcome(message="Software list refreshed")


def _update_progress(ctx: Context, line: str) -> None:
    if line.startswith(("Get:", "Hit:")):
        ctx.progress(50, "Checking for available software…")


def installed_packages(ctx: Context, packages: tuple[str, ...]) -> set[str]:
    """Which of ``packages`` dpkg already reports as fully installed.

    Queries the whole package list rather than naming the packages: asking
    ``dpkg-query`` about a package that isn't installed makes it exit non-zero and
    write to stderr, which is a perfectly normal answer to "is this installed?" but
    reads as a failure in the logs. One larger query that always succeeds is quieter
    and no slower in any way that matters here.
    """
    if not packages:
        return set()
    result = ctx.run(
        ["/usr/bin/dpkg-query", "-W", "-f=${Package}:${Status}\\n"],
        timeout=60.0,
    )
    wanted = {p.partition(":")[0] for p in packages}
    present: set[str] = set()
    for line in result.stdout.splitlines():
        name, _, status = line.partition(":")
        if name in wanted and status.strip().endswith("ok installed"):
            present.add(name)
    return present


def _prepare_offline_repo(ctx: Context) -> None:
    """Build a Packages index over the kit's .deb cache and point apt at it.

    Plan 4.1's offline mode: ``dpkg-scanpackages`` over ``<usb>/packages``, then
    install with ``--no-download`` so apt never reaches for the network.
    """
    if ctx.usb_kit is None:
        msg = "offline install requested without a USB kit path"
        raise StepFailed(msg, hint="Re-run setup with the USB stick plugged in.")
    packages_dir = ctx.usb_kit / "packages"
    if not ctx.dry_run and not packages_dir.is_dir():
        msg = f"no package cache at {packages_dir}"
        raise StepFailed(
            msg,
            hint=(
                "This USB stick doesn't carry the offline software cache. Connect to "
                "the internet, or use the full FlashGames USB kit."
            ),
        )

    index = packages_dir / "Packages"
    if not ctx.exists(index):
        ctx.progress(15, "Reading the software cache on the USB stick…")
        scan = ctx.run(
            ["/usr/bin/dpkg-scanpackages", str(packages_dir), "/dev/null"],
            timeout=120.0,
        )
        if not scan.ok:
            msg = "could not index the USB package cache"
            raise StepFailed(msg, hint="The USB kit may be incomplete.")
        ctx.write_file(index, scan.stdout)

    ctx.write_file(Path(USB_SOURCES), usb_sources_content(packages_dir))
    # Offline this cannot reach the network sources; that is expected and its exit
    # code is deliberately ignored, the file: source still gets indexed.
    ctx.run([APT_GET, "update"], timeout=300.0)


def apt_install(ctx: Context, step: ProvisionStep) -> StepOutcome:
    """Install a validated package set, reporting progress per package."""
    packages = validate_packages(step.packages)

    already = installed_packages(ctx, packages)
    outstanding = tuple(p for p in packages if p.partition(":")[0] not in already)
    if not outstanding:
        return StepOutcome(
            skipped=True, message=f"Already installed ({len(packages)} packages)"
        )

    if ctx.offline:
        _prepare_offline_repo(ctx)

    argv = [APT_GET, "install", "-y", "--install-recommends"]
    if ctx.offline:
        argv.append("--no-download")
    argv.extend(outstanding)

    total = len(outstanding)
    done = 0

    def on_line(line: str) -> None:
        nonlocal done
        if line.startswith(("Setting up ", "Unpacking ")):
            name = line.split()[2] if len(line.split()) > 2 else ""
            if line.startswith("Setting up "):
                done += 1
            pct = 10 + int(85 * min(done, total) / max(total, 1))
            friendly = name.split(":")[0].removesuffix(".") or "software"
            ctx.progress(pct, f"Installing {friendly}…")

    ctx.progress(10, f"Installing {total} package{'s' if total != 1 else ''}…")
    result = ctx.run(argv, timeout=3600.0, on_line=on_line)

    if not result.ok:
        raise StepFailed(
            _apt_error(result.output), hint=_apt_hint(result.output, outstanding)
        )

    return StepOutcome(message=f"Installed {', '.join(outstanding)}")


def _apt_error(output: str) -> str:
    """The most useful single line from an apt failure."""
    for line in reversed(output.splitlines()):
        if line.startswith("E:"):
            return line.removeprefix("E:").strip()
    tail = output.strip().splitlines()
    return tail[-1] if tail else "apt-get did not finish"


def _apt_hint(output: str, packages: tuple[str, ...]) -> str:
    """Plain-English next step for the common apt failures."""
    lowered = output.lower()
    if "unable to locate package" in lowered:
        return (
            "That software isn't available for this version of Ubuntu. FlashGames can "
            "fall back to the Wine that comes with your system — try setup again and "
            "it will offer that instead."
        )
    if "could not get lock" in lowered or "is another process using it" in lowered:
        return (
            "Another program is installing software right now. Wait for it to finish — "
            "Ubuntu's own updater is the usual culprit — then run setup again."
        )
    if "no space left" in lowered:
        return "The disk is full. Free up a few gigabytes and run setup again."
    if "temporary failure resolving" in lowered or "connection failed" in lowered:
        return (
            "The download failed. Check the internet connection and try again, or use "
            "a FlashGames USB kit, which needs no connection."
        )
    return (
        f"Setup couldn't install {', '.join(packages)}. The full detail is in the log."
    )
