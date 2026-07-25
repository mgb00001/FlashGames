"""The headless entry point, driven exactly as the tests and support would."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from flashgames import __version__
from flashgames.cli import main
from tests import discs


def test_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])

    assert exit_info.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_no_arguments_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    code = main([])

    assert code == 64
    assert "usage:" in capsys.readouterr().out


def test_doctor_prints_a_report(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["doctor"])
    out = capsys.readouterr().out

    # This test runs off Linux in CI-on-Windows and on Linux in CI proper, so the
    # verdict differs; the report structure does not.
    assert code in (0, 2)
    assert "health check" in out
    assert "Operating system" in out


def test_doctor_json_is_machine_readable(capsys: pytest.CaptureFixture[str]) -> None:
    main(["doctor", "--json"])

    payload = json.loads(capsys.readouterr().out)

    assert payload["app_version"] == __version__
    assert payload["verdict"] in ("ready", "ready_with_warnings", "blocked")
    assert {c["key"] for c in payload["checks"]} >= {"os", "cpu", "ram"}


def test_titles_lists_the_bundled_database(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["titles"]) == 0
    out = capsys.readouterr().out

    assert "Jazz Jackrabbit 2" in out
    assert "The Sims 2: University" in out
    # Add-ons must show which prefix they land in.
    assert "prefix group: the-sims-2" in out


def test_titles_json(capsys: pytest.CaptureFixture[str]) -> None:
    main(["titles", "--json"])

    payload = json.loads(capsys.readouterr().out)

    assert any(t["id"] == "jazz-jackrabbit-2" for t in payload)


def test_scan_reports_a_clean_disc(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = discs.make_plain_disc(tmp_path / "GAMEDISC")

    assert main(["scan", str(root)]) == 0
    out = capsys.readouterr().out

    assert "GREEN" in out
    assert "fingerprint: fg1:" in out
    assert "Suggested next steps" in out


def test_scan_reports_safedisc_as_red(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = discs.make_safedisc_disc(tmp_path / "GAMEDISC")

    main(["scan", str(root)])
    out = capsys.readouterr().out

    assert "RED" in out
    assert "safedisc" in out
    assert "secdrv.sys" in out


def test_scan_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = discs.make_securom_disc(tmp_path / "GAMEDISC")

    main(["scan", str(root), "--json"])
    payload = json.loads(capsys.readouterr().out)

    assert payload["playability"] == "red"
    assert payload["findings"][0]["scheme"] == "securom"


def test_scan_rejects_a_path_that_is_not_a_folder(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "file.txt"
    target.write_text("x", encoding="ascii")

    assert main(["scan", str(target)]) == 64
    assert "not a folder" in capsys.readouterr().err


def test_scan_label_override_is_used(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = discs.make_plain_disc(tmp_path / "unlabelled")

    main(["scan", str(root), "--label", "GAMEDISC", "--json"])
    payload = json.loads(capsys.readouterr().out)

    assert payload["scan"]["volume_label"] == "GAMEDISC"


def test_an_unexpected_error_does_not_show_a_traceback(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import flashgames.probe.report as report_module

    def explode(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("the drive fell off")

    monkeypatch.setattr(report_module, "build_report", explode)

    code = main(["doctor"])
    captured = capsys.readouterr()

    assert code == 1
    assert "Something went wrong" in captured.err
    assert "Traceback" not in captured.err

    # The traceback is not lost, it just isn't shown to the user.
    from flashgames.core.paths import paths

    assert "Traceback" in paths().log_file.read_text(encoding="utf-8")
