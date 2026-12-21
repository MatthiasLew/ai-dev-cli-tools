from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine, inspect

from collector.app import storage
from collector.app.main import app, lifespan, readiness_check
from collector.app.models import TelemetryEvent


def test_lifespan_initializes_only_current_engine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = storage.engine
    isolated = create_engine(f"sqlite:///{tmp_path / 'isolated.sqlite'}")
    monkeypatch.setattr(storage, "engine", isolated)

    async def start_and_stop() -> None:
        async with lifespan(app):
            assert inspect(isolated).has_table(TelemetryEvent.__tablename__)

    try:
        # Never connect to the import-time engine in this regression, even
        # on the old implementation.
        with patch.object(original, "connect", side_effect=AssertionError("old engine used")):
            asyncio.run(start_and_stop())
    finally:
        isolated.dispose()


def test_readiness_checks_current_engine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    original = storage.engine
    isolated = create_engine(f"sqlite:///{tmp_path / 'isolated.sqlite'}")
    monkeypatch.setattr(storage, "engine", isolated)
    try:
        with patch.object(
            original, "connect", side_effect=AssertionError("old engine used")
        ) as old:
            response = asyncio.run(readiness_check())
            assert response.status_code == 200
            old.assert_not_called()
            with patch.object(isolated, "connect", side_effect=RuntimeError("test DB offline")):
                assert asyncio.run(readiness_check()).status_code == 503
            old.assert_not_called()
    finally:
        isolated.dispose()


def test_explicit_engine_remains_supported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    current = create_engine(f"sqlite:///{tmp_path / 'current.sqlite'}")
    explicit = create_engine(f"sqlite:///{tmp_path / 'explicit.sqlite'}")
    monkeypatch.setattr(storage, "engine", current)
    try:
        storage.init_db(explicit)
        assert inspect(explicit).has_table(TelemetryEvent.__tablename__)
        assert not inspect(current).has_table(TelemetryEvent.__tablename__)
        with patch.object(current, "connect", side_effect=AssertionError("unexpected engine")):
            assert storage.check_db_health(explicit)
    finally:
        current.dispose()
        explicit.dispose()
