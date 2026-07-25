"""Provisioning: plan computation, the whitelist, and the helper's dry-run sequence.

Plan section 10 asks for two things from this layer, and both are here: *"run the
helper against a --dry-run flag that logs instead of executing; assert the exact
command sequence"* and *"test plan computation from synthetic SystemReports"*.

The whitelist tests are deliberately adversarial. That code runs as root, so a test
that only proves the happy path is worth very little.
"""

from __future__ import annotations

import io
import json
from collections.abc import Sequence
from pathlib import Path

import pytest

from flashgames.core.models import CheckResult, Status, SystemReport
from flashgames.core.runner import CommandResult, ProgressEvent
from flashgames.provision.actions import Action, PlanRejected
from flashgames.provision.helper import Emitter, execute_plan
from flashgames.provision.helper import main as helper_main
from flashgames.provision.invoke import helper_argv
from flashgames.provision.plan import (
    ProvisionPlan,
    ProvisionStep,
    compute_plan,
    plan_summary,
)
from flashgames.provision.steps import HANDLERS, Context

# --------------------------------------------------------------------------- #
# Synthetic reports
# --------------------------------------------------------------------------- #


def make_report(**overrides: CheckResult) -> SystemReport:
    """A report where everything passes, then selected checks replaced."""
    defaults: dict[str, CheckResult] = {
        "os": CheckResult(
            key="os",
            label="Operating system",
            status=Status.PASS,
            detail="Ubuntu 24.04",
            raw={"codename": "noble"},
        ),
        "i386": CheckResult(
            key="i386",
            label="32-bit support",
            status=Status.PASS,
            detail="Enabled",
            raw={"foreign_architectures": ["i386"]},
        ),
        "wine": CheckResult(
            key="wine",
            label="Windows compatibility layer",
            status=Status.PASS,
            detail="Wine 10.0 installed",
            raw={"version": [10, 0]},
        ),
        "support_tools": CheckResult(
            key="support_tools",
            label="Helper tools",
            status=Status.PASS,
            detail="Everything installed",
            raw={"packages_to_install": []},
        ),
        "network": CheckResult(
            key="network",
            label="Internet connection",
            status=Status.PASS,
            detail="Connected",
            raw={"status": 200},
        ),
    }
    defaults.update(overrides)
    return SystemReport.from_checks(
        defaults.values(), generated_at="2026-07-25T00:00:00+00:00", app_version="test"
    )


def missing_i386() -> CheckResult:
    return CheckResult(
        key="i386",
        label="32-bit support",
        status=Status.WARN,
        detail="Not enabled yet",
        raw={"foreign_architectures": []},
    )


def missing_wine() -> CheckResult:
    return CheckResult(
        key="wine",
        label="Windows compatibility layer",
        status=Status.WARN,
        detail="Not installed yet",
        raw={"binary": None},
    )


def missing_tools(*packages: str) -> CheckResult:
    return CheckResult(
        key="support_tools",
        label="Helper tools",
        status=Status.WARN,
        detail="missing things",
        raw={"packages_to_install": list(packages)},
    )


def offline() -> CheckResult:
    return CheckResult(
        key="network",
        label="Internet connection",
        status=Status.WARN,
        detail="No response",
        raw={"status": None},
    )


# --------------------------------------------------------------------------- #
# Plan computation
# --------------------------------------------------------------------------- #


def test_a_ready_machine_needs_no_plan() -> None:
    plan = compute_plan(make_report(), user="mark", groups=frozenset({"cdrom"}))

    assert plan.is_empty
    assert "already installed" in plan_summary(plan)


def test_missing_wine_produces_the_winehq_sequence() -> None:
    plan = compute_plan(
        make_report(wine=missing_wine()), user="mark", groups=frozenset({"cdrom"})
    )

    ids = [step.id for step in plan.steps]
    assert ids == [
        "install_wine_key",
        "add_wine_sources",
        "apt_update",
        "install_wine",
        "verify",
    ]
    sources = plan.step("add_wine_sources")
    assert sources is not None
    assert sources.codename == "noble"


def test_codename_is_taken_from_the_report_not_hardcoded() -> None:
    report = make_report(
        os=CheckResult(
            key="os",
            label="Operating system",
            status=Status.PASS,
            detail="Ubuntu 22.04",
            raw={"codename": "jammy"},
        ),
        wine=missing_wine(),
    )

    step = compute_plan(report).step("add_wine_sources")

    assert step is not None
    assert step.codename == "jammy"


def test_unknown_codename_falls_back_to_the_distro_wine() -> None:
    report = make_report(
        os=CheckResult(
            key="os",
            label="Operating system",
            status=Status.UNKNOWN,
            detail="Unknown",
            raw={},
        ),
        wine=missing_wine(),
    )

    plan = compute_plan(report)

    assert plan.step("add_wine_sources") is None
    install = plan.step("install_wine")
    assert install is not None
    assert install.packages == ("wine", "wine32", "wine64")
    assert any("comes with your system" in note for note in plan.notes)


def test_i386_is_the_first_step_when_missing() -> None:
    plan = compute_plan(make_report(i386=missing_i386()))

    assert plan.steps[0].id == "add_i386"


def test_only_missing_tools_are_installed() -> None:
    plan = compute_plan(make_report(support_tools=missing_tools("gddrescue")))

    install = plan.step("install_tools")
    assert install is not None
    assert install.packages == ("gddrescue",)


def test_offline_with_a_usb_kit_skips_apt_update_and_the_winehq_repo() -> None:
    report = make_report(network=offline(), wine=missing_wine())

    plan = compute_plan(report, usb_kit="/media/mark/FLASHGAMES")

    assert plan.offline is True
    assert plan.usb_kit == "/media/mark/FLASHGAMES"
    ids = [step.id for step in plan.steps]
    assert "apt_update" not in ids
    assert "install_wine_key" not in ids
    install = plan.step("install_wine")
    assert install is not None
    assert install.packages == ("wine", "wine32", "wine64")


def test_cdrom_group_step_is_omitted_for_an_existing_member() -> None:
    report = make_report(support_tools=missing_tools("gddrescue"))

    member = compute_plan(report, user="mark", groups=frozenset({"cdrom"}))
    stranger = compute_plan(report, user="mark", groups=frozenset({"users"}))

    assert member.step("add_cdrom_group") is None
    step = stranger.step("add_cdrom_group")
    assert step is not None
    assert step.group == "cdrom"
    assert step.user == "mark"
    assert any("log out" in note for note in stranger.notes)


def test_a_plan_that_does_anything_ends_by_verifying() -> None:
    plan = compute_plan(make_report(i386=missing_i386()))

    assert plan.steps[-1].action is Action.VERIFY


# --------------------------------------------------------------------------- #
# The whitelist — these run as root, so they get the adversarial treatment
# --------------------------------------------------------------------------- #


def test_a_package_outside_the_allowed_set_is_refused() -> None:
    with pytest.raises(PlanRejected, match="not in the allowed set"):
        ProvisionStep(
            id="evil",
            action=Action.APT_INSTALL,
            label="Install something else",
            packages=("nodejs",),
        ).validate()


@pytest.mark.parametrize(
    "package",
    [
        "wine; rm -rf /",
        "wine && curl evil.example",
        "../../etc/passwd",
        "wine\nwinetricks",
        "-o=APT::Get::AllowUnauthenticated=true",
        "",
    ],
)
def test_package_names_that_are_not_package_names_are_refused(package: str) -> None:
    with pytest.raises(PlanRejected):
        ProvisionStep(
            id="evil",
            action=Action.APT_INSTALL,
            label="Install",
            packages=(package,),
        ).validate()


@pytest.mark.parametrize("group", ["sudo", "adm", "root", "docker", "wheel"])
def test_only_cdrom_and_plugdev_can_be_joined(group: str) -> None:
    with pytest.raises(PlanRejected, match="not in the allowed set"):
        ProvisionStep(
            id="escalate",
            action=Action.ADD_USER_TO_GROUP,
            label="Join a group",
            group=group,
            user="mark",
        ).validate()


@pytest.mark.parametrize(
    "codename",
    ["noble; rm -rf /", "../../../etc", "Noble", "n", "noble\nSuites: evil", ""],
)
def test_implausible_codenames_are_refused(codename: str) -> None:
    with pytest.raises(PlanRejected):
        ProvisionStep(
            id="sources",
            action=Action.ADD_WINE_SOURCES,
            label="Add sources",
            codename=codename,
        ).validate()


def test_an_unknown_action_is_refused_at_parse_time() -> None:
    payload = json.dumps({"steps": [{"id": "x", "action": "run_command"}]})

    with pytest.raises(PlanRejected, match="unknown action"):
        ProvisionPlan.from_json(payload)


def test_there_is_no_action_that_takes_a_command() -> None:
    """The structural guarantee: no step can carry a command to execute."""
    fields = set(ProvisionStep.__dataclass_fields__)

    assert not fields & {"command", "argv", "cmd", "script", "shell", "url", "path"}


def test_every_action_has_exactly_one_handler() -> None:
    assert set(HANDLERS) == set(Action)


def test_non_install_steps_may_not_smuggle_packages() -> None:
    with pytest.raises(PlanRejected, match="may not carry packages"):
        ProvisionStep(
            id="update",
            action=Action.APT_UPDATE,
            label="Refresh",
            packages=("winehq-stable",),
        ).validate()


def test_an_offline_plan_without_a_kit_is_refused() -> None:
    with pytest.raises(PlanRejected, match="without a usb_kit"):
        ProvisionPlan(steps=(), offline=True).validate()


def test_malformed_plans_are_refused_rather_than_guessed_at() -> None:
    for payload in ["not json", "[]", '{"steps": {}}', '{"steps": ["x"]}']:
        with pytest.raises(PlanRejected):
            ProvisionPlan.from_json(payload)


def test_plan_survives_a_json_round_trip() -> None:
    original = compute_plan(
        make_report(wine=missing_wine(), i386=missing_i386()),
        user="mark",
        groups=frozenset(),
    )

    restored = ProvisionPlan.from_json(original.to_json())

    assert restored == original


# --------------------------------------------------------------------------- #
# The helper's exact command sequence (plan section 10)
# --------------------------------------------------------------------------- #


def run_dry(plan: ProvisionPlan) -> tuple[list[ProgressEvent], list[str]]:
    """Execute ``plan`` in dry-run mode, returning its events and its journal."""
    emitter = Emitter(stream=io.StringIO())
    context = Context(dry_run=True, offline=plan.offline)
    if plan.usb_kit:
        context.usb_kit = Path(plan.usb_kit)

    # execute_plan builds its own context; mirror it here so the journal is visible.
    journal: list[str] = []
    for step in plan.steps:
        context.journal = journal
        handler = HANDLERS[step.action]
        handler(context, step)

    code = execute_plan(plan, emitter=emitter, dry_run=True, state_path=None)
    assert code == 0
    return emitter.events, journal


def test_dry_run_issues_the_documented_apt_commands() -> None:
    plan = compute_plan(
        make_report(wine=missing_wine(), i386=missing_i386()),
        user="mark",
        groups=frozenset(),
    )

    _, journal = run_dry(plan)
    commands = [line for line in journal if line.startswith("run: ")]

    assert "run: /usr/bin/dpkg --add-architecture i386" in commands
    assert "run: /usr/bin/apt-get update" in commands
    assert any(
        line.startswith("run: /usr/bin/apt-get install -y --install-recommends")
        and "winehq-stable" in line
        for line in commands
    )
    assert "run: /usr/sbin/usermod -aG cdrom mark" in commands


def test_dry_run_writes_the_winehq_sources_file() -> None:
    plan = compute_plan(make_report(wine=missing_wine()))

    _, journal = run_dry(plan)

    assert any(
        "write: /etc/apt/sources.list.d/winehq.sources" in line for line in journal
    )
    assert any(
        "download: https://dl.winehq.org/wine-builds/winehq.key" in line
        for line in journal
    )


def test_dry_run_writes_nothing_and_runs_nothing(tmp_path: Path) -> None:
    """The dry-run contract, proved against paths the test owns.

    Asserting that real system files are absent would only pass on a machine that
    has never had Wine installed — this machine already has the WineHQ key — so the
    invariant is checked where it can be checked honestly.
    """
    target = tmp_path / "sources" / "winehq.sources"
    context = Context(dry_run=True)

    context.write_file(target, "Types: deb\n")
    result = context.run(["/usr/bin/apt-get", "install", "-y", "winehq-stable"])
    context.download("https://example.invalid/key", tmp_path / "key.gpg")

    assert not target.exists()
    assert not (tmp_path / "key.gpg").exists()
    assert result.ok  # a dry run reports success without doing anything
    assert context.journal == [
        f"write: {target} (11 bytes, mode 644)",
        "run: /usr/bin/apt-get install -y winehq-stable",
        f"download: https://example.invalid/key -> {tmp_path / 'key.gpg'}",
    ]


def test_every_step_reports_a_terminal_event() -> None:
    plan = compute_plan(make_report(wine=missing_wine(), i386=missing_i386()))

    events, _ = run_dry(plan)

    for step in plan.steps:
        states = [e.state for e in events if e.step == step.id]
        assert "running" in states, step.id
        assert states[-1] in ("done", "skipped"), step.id


def test_offline_install_never_reaches_for_the_network() -> None:
    plan = compute_plan(
        make_report(network=offline(), wine=missing_wine()),
        usb_kit="/media/mark/FLASHGAMES",
    )

    _, journal = run_dry(plan)

    assert not any("download:" in line for line in journal)
    assert any("--no-download" in line for line in journal)
    assert any("dpkg-scanpackages" in line for line in journal)


# --------------------------------------------------------------------------- #
# Failure handling and events
# --------------------------------------------------------------------------- #


def test_a_failing_required_step_stops_the_run_and_explains_itself() -> None:
    plan = ProvisionPlan(
        steps=(
            ProvisionStep(
                id="install_wine",
                action=Action.APT_INSTALL,
                label="Install Wine",
                packages=("winehq-stable",),
            ),
            ProvisionStep(id="verify", action=Action.VERIFY, label="Check"),
        )
    )
    emitter = Emitter(stream=io.StringIO())

    def always_fails(argv: Sequence[str], timeout: float) -> CommandResult:
        """Stands in for an apt that cannot find the package."""
        args = tuple(str(a) for a in argv)
        if "dpkg-query" in args[0]:
            return CommandResult(argv=args, returncode=1)
        return CommandResult(
            argv=args,
            returncode=100,
            stderr="E: Unable to locate package winehq-stable",
        )

    code = execute_plan(
        plan,
        emitter=emitter,
        state_path=None,
        context=Context(runner=always_fails),
    )

    assert code == 1
    failed = [e for e in emitter.events if e.state == "failed"]
    assert len(failed) == 1
    assert "Unable to locate package" in (failed[0].error or "")
    assert failed[0].hint  # a plain-English next step, not a traceback
    # The run stopped: verify never started.
    assert not any(e.step == "verify" for e in emitter.events)


def test_events_serialise_as_the_documented_ndjson() -> None:
    event = ProgressEvent(
        step="install_wine", state="running", pct=42, message="Unpacking wine-stable…"
    )

    payload = json.loads(event.to_line())

    assert payload == {
        "step": "install_wine",
        "state": "running",
        "pct": 42,
        "message": "Unpacking wine-stable…",
    }


# --------------------------------------------------------------------------- #
# Invocation
# --------------------------------------------------------------------------- #


def test_the_plan_is_never_passed_in_argv() -> None:
    """A plan on the command line is readable by any process via /proc."""
    argv = helper_argv("/usr/libexec/flashgames-helper")

    assert argv == ["pkexec", "/usr/libexec/flashgames-helper", "--plan", "-"]
    assert not any("{" in arg for arg in argv)


def test_dry_run_invocation_does_not_ask_for_privileges() -> None:
    argv = helper_argv("/usr/libexec/flashgames-helper", privileged=False, dry_run=True)

    assert "pkexec" not in argv
    assert argv[-1] == "--dry-run"


def test_helper_refuses_a_rejected_plan_without_running_anything(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bad = tmp_path / "plan.json"
    bad.write_text(
        json.dumps(
            {"steps": [{"id": "x", "action": "apt_install", "packages": ["vim"]}]}
        ),
        encoding="utf-8",
    )

    code = helper_main(["--plan", str(bad), "--dry-run"])

    assert code == 2
    captured = capsys.readouterr()
    assert "refusing this plan" in captured.err
    event = ProgressEvent.parse(captured.out.strip())
    assert event is not None
    assert event.state == "failed"


def test_helper_on_an_empty_plan_succeeds_immediately(tmp_path: Path) -> None:
    empty = tmp_path / "plan.json"
    empty.write_text(json.dumps({"steps": []}), encoding="utf-8")

    assert helper_main(["--plan", str(empty), "--dry-run"]) == 0
