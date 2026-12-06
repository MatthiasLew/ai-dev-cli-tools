from pathlib import Path

import ai_dev_tools.runners.check as check
from ai_dev_tools.utils.subprocess import CommandResult


def test_check_preserves_executed_duration_in_json(tmp_path: Path) -> None:
    import json

    (tmp_path / "delay.py").write_text(
        "import time\ntime.sleep(0.2)\nprint('duration probe passed')\n", encoding="utf-8"
    )
    (tmp_path / ".ai-dev-tools.toml").write_text(
        "[commands]\ntest = 'python delay.py'\n", encoding="utf-8"
    )
    report = check.run_check(tmp_path, "full", use_cache=False)
    result = report.summary["results"][0]
    assert report.status == "success"
    assert result["reuse"] == "executed"
    assert result["cached"] is False
    assert result["duration_seconds"] >= 0.2
    report_path = tmp_path / ".ai/reports/check-full-latest.json"
    saved = json.loads(report_path.read_text(encoding="utf-8"))
    assert saved["summary"]["results"][0]["duration_seconds"] == result["duration_seconds"]


def test_check_uses_configured_commands(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    (tmp_path / ".ai-dev-tools.toml").write_text(
        "[commands]\nlint='python --version'\ntest='python --version'\n", encoding="utf-8"
    )
    calls: list[list[str]] = []

    def fake_run(command: list[str], root: Path) -> CommandResult:
        calls.append(command)
        return CommandResult(command, 0, "ok", "", 0.01)

    monkeypatch.setattr(check, "run_command", fake_run)
    report = check.run_check(tmp_path, "full")
    assert report.status == "success"
    assert calls == [["python", "--version"]]
    assert report.summary["execution"]["cache_hits"] == 1
    assert (tmp_path / ".ai" / "logs").exists()


def test_check_reports_failure(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    (tmp_path / ".ai-dev-tools.toml").write_text("[commands]\ntest='pytest'\n", encoding="utf-8")
    monkeypatch.setattr(
        check,
        "run_command",
        lambda command, root: CommandResult(command, 1, "FAILED test_x\n", "", 0.01),
    )
    report = check.run_check(tmp_path, "fast")
    assert report.status == "failed"
    assert report.summary["results"][0]["first_failure_reason"] == "FAILED test_x"
    assert report.summary["results"][0]["failure_signature"].startswith("failure:")


def test_nonzero_check_result_cannot_report_success(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    (tmp_path / ".ai-dev-tools.toml").write_text("[commands]\ntest='pytest'\n", encoding="utf-8")
    monkeypatch.setattr(
        check,
        "run_command",
        lambda command, root: CommandResult(command, 2, "collection interrupted", "", 0.01),
    )

    report = check.run_check(tmp_path, "full", use_cache=False)

    result = report.summary["results"][0]
    assert result["exit_code"] == 2
    assert result["status"] == "failed"


def test_changed_mode_reports_mixed_change_fallback(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    (tmp_path / ".ai-dev-tools.toml").write_text("[commands]\ntest='pytest'\n", encoding="utf-8")

    def fake_run(command: list[str], root: Path, timeout_seconds: int = 300) -> CommandResult:
        if command[:2] == ["git", "diff"]:
            return CommandResult(command, 0, "M\0src/app.py\0", "", 0.01)
        if command[:3] == ["git", "ls-files", "--others"]:
            return CommandResult(command, 0, "tests/test_app.py\0", "", 0.01)
        if command[:3] == ["git", "rev-parse", "--show-toplevel"]:
            return CommandResult(command, 0, str(tmp_path), "", 0.01)
        if command[:2] == ["git", "rev-parse"]:
            return CommandResult(command, 1, "", "no upstream", 0.01)
        return CommandResult(command, 0, "2 passed, 1 skipped in 0.1s", "", 0.01)

    monkeypatch.setattr(check, "run_command", fake_run)
    report = check.run_check(tmp_path, "changed")
    changed = report.summary["changed_analysis"]
    assert changed["strategy"] == "mixed_changes"
    assert changed["confidence"] == "low"
    assert changed["changed_files"] == ["src/app.py", "tests/test_app.py"]
    result = report.summary["results"][0]
    assert result["passed"] == 2
    assert result["skipped"] == 1
    assert result["tests_total"] == 3
