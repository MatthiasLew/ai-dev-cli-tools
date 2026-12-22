from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from ai_dev_tools.community.config import load_community_config
from ai_dev_tools.community.queue import queue_size


def test_prepare_ci_profile_creates_fresh_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    parent = tmp_path / "existing"
    parent.mkdir()
    marker = parent / "community_telemetry.json"
    marker.write_text('{"telemetry_level":"research"}', encoding="utf-8")
    runner = tmp_path / "runner"
    runner.mkdir()
    env_file = tmp_path / "github_env"
    env_file.write_text("EXISTING=keep\n", encoding="utf-8")
    env = {
        **os.environ,
        "AI_DEV_CI_PROFILE_ROOT": str(runner),
        "GITHUB_ENV": str(env_file),
        "AI_DEV_COMMUNITY_TELEMETRY_CONFIG_DIR": str(parent),
        "AI_DEV_COMMUNITY_TELEMETRY_DATA_DIR": str(parent),
        "AI_DEV_COMMUNITY_TELEMETRY_ENDPOINT": "http://127.0.0.1:9/events",
    }
    script = Path(__file__).resolve().parents[2] / "scripts" / "prepare_ci_profile.py"
    subprocess.run([sys.executable, str(script)], env=env, check=True)
    values = dict(line.split("=", 1) for line in env_file.read_text(encoding="utf-8").splitlines())
    assert values.pop("EXISTING") == "keep"
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    assert Path(values["AI_DEV_COMMUNITY_TELEMETRY_CONFIG_DIR"]).parent.parent == runner.resolve()
    assert values["AI_DEV_COMMUNITY_TELEMETRY_ENDPOINT"] == ""
    assert not load_community_config().is_enabled
    assert queue_size() == 0
    assert marker.read_text(encoding="utf-8") == '{"telemetry_level":"research"}'
