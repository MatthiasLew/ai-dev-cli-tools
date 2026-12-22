from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import venv
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
BUILD = ROOT / "build"


def main() -> int:
    temp_root: Path | None = None
    try:
        _remove_build_artifacts()
        _run([sys.executable, "-m", "build"], ROOT)
        wheel = _find_single_wheel()
        temp_root = Path(tempfile.mkdtemp(prefix="ai dev wheel smoke "))
        venv_dir = temp_root / "clean venv"
        project_dir = temp_root / "project with spaces"
        _create_sample_project(project_dir)
        venv.EnvBuilder(with_pip=True, clear=True).create(venv_dir)
        pip = _venv_python(venv_dir)
        _run(
            [str(pip), "-m", "pip", "install", "--no-index", "--no-deps", str(wheel)],
            project_dir,
        )
        entrypoint = entrypoint_path(venv_dir)
        if not entrypoint.exists():
            raise SmokeError(f"missing installed entrypoint: {entrypoint}")
        _smoke_entrypoint(entrypoint, project_dir)
        print(f"Installed wheel smoke passed: {wheel.name}")
        return 0
    except SmokeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    finally:
        if temp_root is not None and temp_root.exists():
            shutil.rmtree(temp_root, ignore_errors=True)


def entrypoint_path(venv_dir: Path) -> Path:
    if os.name == "nt":
        return venv_dir / "Scripts" / "ai-dev.exe"
    return venv_dir / "bin" / "ai-dev"


def _venv_python(venv_dir: Path) -> Path:
    if os.name == "nt":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def _remove_build_artifacts() -> None:
    for path in (DIST, BUILD):
        if path.exists():
            resolved = path.resolve()
            resolved.relative_to(ROOT.resolve())
            shutil.rmtree(resolved)


def _find_single_wheel() -> Path:
    wheels = sorted(DIST.glob("*.whl"))
    if len(wheels) != 1:
        raise SmokeError(f"expected exactly one wheel in {DIST}, found {len(wheels)}")
    return wheels[0]


def _create_sample_project(project_dir: Path) -> None:
    project_dir.mkdir(parents=True)
    (project_dir / "pyproject.toml").write_text(
        "[project]\nname = 'installed-wheel-smoke'\nversion = '0.0.0'\n",
        encoding="utf-8",
    )
    (project_dir / "README.md").write_text("installed wheel smoke\n", encoding="utf-8")


def _smoke_entrypoint(entrypoint: Path, cwd: Path) -> None:
    # The installed CLI runs in a separate process, outside pytest fixtures.
    # A clean venv alone does not isolate a user's opted-in telemetry profile.
    with tempfile.TemporaryDirectory(prefix="ai-dev-smoke-profile-") as directory:
        profile = Path(directory)
        env = os.environ.copy()
        env["AI_DEV_COMMUNITY_TELEMETRY_CONFIG_DIR"] = str(profile / "config")
        env["AI_DEV_COMMUNITY_TELEMETRY_DATA_DIR"] = str(profile / "data")
        env.pop("AI_DEV_COMMUNITY_TELEMETRY_ENDPOINT", None)
        env.pop("AI_DEV_COMMUNITY_TELEMETRY_NO_AUTO_FLUSH", None)
        _smoke_entrypoint_with_env(entrypoint, cwd, env)


def _smoke_entrypoint_with_env(entrypoint: Path, cwd: Path, env: dict[str, str]) -> None:
    _run([str(entrypoint), "--version"], cwd, env=env)
    json_commands = [
        [str(entrypoint), "capabilities", "--json"],
        [str(entrypoint), "doctor", "--json"],
        [str(entrypoint), "scan", "--json"],
        [str(entrypoint), "bootstrap", "--explain", "--json"],
        [str(entrypoint), "map", "--json"],
    ]
    for command in json_commands:
        result = _run(command, cwd, env=env)
        _assert_report_json(result.stdout, command[1])
    _run([str(entrypoint), "check", "--mode", "changed", "--explain"], cwd, env=env)
    _run(
        [
            str(entrypoint),
            "context",
            "build",
            "--task",
            "installed wheel smoke",
            "--explain",
        ],
        cwd,
        env=env,
    )
    initialize = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2025-06-18"},
        }
    )
    project_status = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "project_status", "_meta": {"progressToken": "wheel-smoke"}},
        }
    )
    mcp_result = _run(
        [str(entrypoint), "--project", str(cwd), "mcp", "serve"],
        cwd,
        input_text=f"{initialize}\n{project_status}\n",
        env=env,
    )
    initialized, status_response = (json.loads(line) for line in mcp_result.stdout.splitlines())
    if initialized.get("result", {}).get("serverInfo", {}).get("name") != "ai-dev-cli-tools":
        raise SmokeError("installed MCP entrypoint did not initialize")
    status = status_response.get("result", {})
    if status.get("isError") is not False or "structuredContent" not in status:
        raise SmokeError("installed MCP entrypoint did not accept tools/call request metadata")
    _smoke_check_duration(entrypoint, cwd, env)


def _smoke_check_duration(entrypoint: Path, cwd: Path, env: dict[str, str]) -> None:
    # Run real Ruff from the development environment through the installed wheel.
    # The wheel's venv remains independent and contains no editable source install.
    (cwd / "sample.py").write_text("value = 1\n", encoding="utf-8")
    (cwd / ".ai-dev-tools.toml").write_text(
        '[commands]\nlint = "python -m ruff check sample.py"\n', encoding="utf-8"
    )
    result = _run(
        [str(entrypoint), "--json", "check", "--mode", "fast", "--no-cache"],
        cwd,
        env={
            **env,
            "PATH": str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", ""),
        },
    )
    _assert_report_json(result.stdout, "check")
    payload = json.loads(result.stdout)
    checks = payload["summary"]["results"]
    if len(checks) != 1:
        raise SmokeError(f"expected one installed Ruff check, found {len(checks)}")
    check = checks[0]
    duration = check.get("duration_seconds", 0)
    if check.get("cached") is not False or duration <= 0:
        raise SmokeError("installed non-cached Ruff check lost measured subprocess duration")
    aggregate = payload["summary"]["execution"]["aggregate_subprocess_seconds"]
    if duration != aggregate:
        raise SmokeError("installed per-check duration differs from subprocess aggregate")
    saved = json.loads((cwd / ".ai/reports/check-fast-latest.json").read_text(encoding="utf-8"))
    if saved["summary"]["results"][0]["duration_seconds"] != duration:
        raise SmokeError("saved report lost installed check duration")
    print(f"Installed Ruff duration verified: {duration}s")


def _assert_report_json(output: str, command: str) -> None:
    try:
        payload: dict[str, Any] = json.loads(output)
    except json.JSONDecodeError as exc:
        raise SmokeError(f"{command} did not return JSON: {exc}") from exc
    required = {"schema_version", "tool_version", "command", "status", "summary"}
    missing = required - set(payload)
    if missing:
        raise SmokeError(f"{command} JSON missing fields: {sorted(missing)}")
    if payload["status"] not in {"success", "partial", "warning"}:
        raise SmokeError(f"{command} returned unexpected status: {payload['status']}")


def _run(
    command: list[str],
    cwd: Path,
    *,
    input_text: str | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        command,
        cwd=cwd,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        input=input_text,
        env=env,
        shell=False,
        timeout=180,
    )
    if result.returncode != 0:
        rendered = " ".join(command)
        raise SmokeError(
            f"command failed ({result.returncode}): {rendered}\n"
            f"STDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
        )
    return result


class SmokeError(RuntimeError):
    pass


if __name__ == "__main__":
    raise SystemExit(main())
