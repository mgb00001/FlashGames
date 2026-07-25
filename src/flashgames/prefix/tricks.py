"""Running winetricks verbs into a prefix.

Plan section 4.2's first remediation action: *"Install runtimes — run the title's
winetricks verbs into its prefix."* The verbs come from the title database, never
from user input, and are validated against a conservative pattern before they reach
a command line.

winetricks is slow and chatty. Verbs are run one at a time rather than in a single
invocation so that a failure names the verb that failed, and so progress can be
reported per verb instead of as one long stall.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from flashgames.core.log import get_logger
from flashgames.core.models import WineArch
from flashgames.core.runner import CommandResult, arun
from flashgames.prefix.env import wine_env, winetricks_binary

__all__ = ["TricksOutcome", "VerbResult", "install_verbs", "validate_verb"]

log = get_logger(__name__)

#: winetricks verbs are lowercase alphanumerics with dots, underscores and dashes —
#: 'd3dx9', 'vcrun2005', 'dotnet20sp2'. Anything else is not a verb.
VERB_RE = re.compile(r"\A[a-z][a-z0-9._-]{0,40}\Z")

#: A verb that reboots or reconfigures the prefix wholesale is refused: the app
#: manages prefix lifecycle itself and these would fight it.
REFUSED_VERBS = frozenset({"annihilate", "shell", "cmd", "regedit", "uninstaller"})

#: winetricks exits 0 on success. It is also common for a verb to be already
#: installed, which it reports on stdout while still exiting 0.
ALREADY_INSTALLED = "already installed"


class InvalidVerb(ValueError):
    """A winetricks verb that did not look like one."""


def validate_verb(verb: str) -> str:
    """Return ``verb`` if it is a plausible winetricks verb, else raise."""
    if not VERB_RE.match(verb):
        msg = f"{verb!r} is not a valid winetricks verb"
        raise InvalidVerb(msg)
    if verb in REFUSED_VERBS:
        msg = f"{verb!r} is not a verb FlashGames will run"
        raise InvalidVerb(msg)
    return verb


@dataclass(frozen=True, slots=True)
class VerbResult:
    """What happened for one verb."""

    verb: str
    ok: bool
    already_present: bool = False
    detail: str = ""


@dataclass
class TricksOutcome:
    """The result of installing a set of verbs."""

    results: list[VerbResult] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return all(r.ok for r in self.results)

    @property
    def failed(self) -> list[VerbResult]:
        return [r for r in self.results if not r.ok]

    @property
    def message(self) -> str:
        if not self.results:
            return "Nothing extra was needed."
        if self.ok:
            installed = [r.verb for r in self.results if not r.already_present]
            if not installed:
                return "The extra Windows pieces were already installed."
            return f"Installed {len(installed)} extra Windows piece(s)."
        names = ", ".join(r.verb for r in self.failed)
        return (
            f"Couldn't install {names}. The game may still run — try it, and if it "
            "complains about a missing file, this is the first thing to retry."
        )


async def install_verbs(
    prefix: Path,
    verbs: Sequence[str],
    *,
    arch: WineArch = WineArch.WIN32,
    on_progress: Callable[[int, str], None] | None = None,
    timeout: float = 1800.0,
) -> TricksOutcome:
    """Install each verb into ``prefix``, reporting progress as it goes."""
    outcome = TricksOutcome()
    if not verbs:
        return outcome

    binary = winetricks_binary()
    env = wine_env(prefix, arch=arch)
    # Unattended: winetricks otherwise stops on GUI dialogs nobody is watching.
    env["WINETRICKS_GUI"] = "none"
    env["W_OPT_UNATTENDED"] = "1"

    total = len(verbs)
    for index, raw in enumerate(verbs, 1):
        verb = validate_verb(raw)
        if on_progress is not None:
            pct = int(100 * (index - 1) / total)
            on_progress(pct, f"Installing {verb}…")

        result = await arun(
            [binary, "-q", "--unattended", verb],
            env=env,
            timeout=timeout,
        )
        outcome.results.append(_interpret(verb, result))

    if on_progress is not None:
        on_progress(100, outcome.message)
    return outcome


def _interpret(verb: str, result: CommandResult) -> VerbResult:
    output = result.output
    already = ALREADY_INSTALLED in output.lower()
    if result.ok:
        return VerbResult(verb=verb, ok=True, already_present=already)
    log.warning("winetricks %s exited %s", verb, result.returncode)
    return VerbResult(
        verb=verb,
        ok=False,
        detail=_last_meaningful_line(output) or f"exit code {result.returncode}",
    )


def _last_meaningful_line(output: str) -> str:
    for line in reversed(output.splitlines()):
        stripped = line.strip()
        if stripped and not stripped.startswith("+"):
            return stripped[:200]
    return ""
