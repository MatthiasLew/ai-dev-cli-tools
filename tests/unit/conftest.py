"""Reject accidental real HTTP in all unit tests, except named loopback tests."""

import threading
import urllib.parse
import urllib.request
from collections.abc import Iterator
from typing import Any

import pytest

from ai_dev_tools.community.service import wait_for_autoflush


@pytest.fixture(autouse=True)
def reject_unmocked_telemetry_http(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    # Keep the actual local collector and dashboard transport tests intact.
    # Other unit tests must explicitly provide a transport double, regardless
    # of their filename. Even the two exceptions cannot contact remote hosts.
    uses_local_server = (request.node.path.name, request.node.name) in {
        (
            "test_community_telemetry_cli.py",
            "test_cli_telemetry_sharing_flush_with_mock_collector",
        ),
        ("test_integrations_dashboard.py", "test_dashboard_http_is_loopback_read_only"),
    }
    original_open = urllib.request.urlopen
    attempts: list[None] = []

    def reject(url: str | urllib.request.Request, *args: Any, **kwargs: Any) -> Any:
        if uses_local_server:
            address = url.full_url if isinstance(url, urllib.request.Request) else url
            parsed = urllib.parse.urlsplit(address)
            if (
                parsed.scheme == "http"
                and parsed.hostname == "127.0.0.1"
                and parsed.username is None
                and parsed.password is None
                and parsed.port is not None
            ):
                return original_open(url, *args, **kwargs)
        # Do not log request URL, headers or body. Track the attempt even when
        # application code deliberately handles the resulting network error.
        attempts.append(None)
        raise OSError("Unmocked HTTP is forbidden in offline unit tests")

    monkeypatch.setattr("urllib.request.urlopen", reject)
    yield
    wait_for_autoflush(timeout=1.0)
    # A test may have reset the service thread reference during cleanup.
    workers = [
        thread for thread in threading.enumerate() if thread.name == "ai-dev-community-autoflush"
    ]
    for worker in workers:
        worker.join(timeout=1.0)
    assert not any(worker.is_alive() for worker in workers), "Telemetry worker leaked past test"
    assert not attempts, (
        f"{len(attempts)} unmocked HTTP attempt(s); use an explicit transport double"
    )
