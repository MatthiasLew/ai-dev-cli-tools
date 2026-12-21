from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from ai_dev_tools.cli import main
from scripts.test_installed_package import entrypoint_path


def test_cli_accepts_json_after_subcommand(tmp_path: Path, capsys) -> None:  # type: ignore[no-untyped-def]
    assert main(["capabilities", "--json", "--project", str(tmp_path)]) == 0
    output = capsys.readouterr().out
    assert '"command": "capabilities"' in output


def test_cli_accepts_project_after_subcommand_global_flag(tmp_path: Path, capsys) -> None:  # type: ignore[no-untyped-def]
    (tmp_path / "README.md").write_text("docs", encoding="utf-8")
    assert main(["scan", "--json", "--project", str(tmp_path)]) == 0
    output = capsys.readouterr().out
    assert json.loads(output)["project_root"] == str(tmp_path.resolve())


def test_installed_package_entrypoint_path_windows(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(os, "name", "nt")
    assert entrypoint_path(tmp_path) == tmp_path / "Scripts" / "ai-dev.exe"


def test_installed_package_entrypoint_path_posix(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(os, "name", "posix")
    assert entrypoint_path(tmp_path) == tmp_path / "bin" / "ai-dev"


def test_installed_smoke_does_not_inherit_telemetry_profile(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from scripts import test_installed_package as smoke

    # Synthetic opted-in parent; never read the real developer's profile.
    cfg = tmp_path / "parent-config"
    data = tmp_path / "parent-data"
    cfg.mkdir()
    data.mkdir()
    parent = cfg / "community_telemetry.json"
    parent.write_text('{"telemetry_level":"research"}', encoding="utf-8")
    marker = data / "queued.json"
    marker.write_text("synthetic event", encoding="utf-8")
    monkeypatch.setenv("AI_DEV_COMMUNITY_TELEMETRY_CONFIG_DIR", str(cfg))
    monkeypatch.setenv("AI_DEV_COMMUNITY_TELEMETRY_DATA_DIR", str(data))
    monkeypatch.setenv("AI_DEV_COMMUNITY_TELEMETRY_ENDPOINT", "https://fixture.invalid/events")
    project = tmp_path / "project"
    project.mkdir()
    calls: list[list[str]] = []

    def fake_run(
        command: list[str],
        cwd: Path,
        *,
        env: dict[str, str] | None = None,
        input_text: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        calls.append(command[1:])
        assert env is not None, "smoke child inherited ambient profile"
        assert Path(env["AI_DEV_COMMUNITY_TELEMETRY_CONFIG_DIR"]) != cfg
        assert Path(env["AI_DEV_COMMUNITY_TELEMETRY_DATA_DIR"]) != data
        assert not Path(env["AI_DEV_COMMUNITY_TELEMETRY_CONFIG_DIR"]).exists()
        assert "AI_DEV_COMMUNITY_TELEMETRY_ENDPOINT" not in env
        if input_text:
            body = (
                '{"result":{"serverInfo":{"name":"ai-dev-cli-tools"}}}\n'
                '{"result":{"isError":false,"structuredContent":{}}}\n'
            )
        else:
            body = json.dumps(
                {
                    "schema_version": 1,
                    "tool_version": "test",
                    "command": "check",
                    "status": "success",
                    "summary": {
                        "results": [{"cached": False, "duration_seconds": 1}],
                        "execution": {"aggregate_subprocess_seconds": 1},
                    },
                }
            )
            if "--mode" in command and "fast" in command:
                report = cwd / ".ai/reports/check-fast-latest.json"
                report.parent.mkdir(parents=True, exist_ok=True)
                report.write_text(body, encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, body, "")

    monkeypatch.setattr(smoke, "_run", fake_run)
    smoke._smoke_entrypoint(project / "ai-dev", project)
    assert len(calls) == 10
    assert parent.read_text(encoding="utf-8") == '{"telemetry_level":"research"}'
    assert marker.read_text(encoding="utf-8") == "synthetic event"
