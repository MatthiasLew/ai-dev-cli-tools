"""Keep client tests independent of the developer's community telemetry profile."""

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def isolate_client_community_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Tests start with fresh, disabled-by-default local settings. Tests that
    # exercise opt-in delivery can still configure their own endpoint and queue.
    monkeypatch.setenv("AI_DEV_COMMUNITY_TELEMETRY_CONFIG_DIR", str(tmp_path / "community-config"))
    monkeypatch.setenv("AI_DEV_COMMUNITY_TELEMETRY_DATA_DIR", str(tmp_path / "community-data"))
    monkeypatch.delenv("AI_DEV_COMMUNITY_TELEMETRY_ENDPOINT", raising=False)
