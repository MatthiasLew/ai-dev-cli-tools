from pathlib import Path

import pytest

pytest_plugins = ["pytester"]


def test_offline_guard_detects_swallowed_http_error(pytester: pytest.Pytester) -> None:
    fixture_source = Path(__file__).with_name("conftest.py").read_text(encoding="utf-8")
    # The fallback transport is also a double, so even a missing or broken
    # guard cannot cause an actual network request during this regression.
    pytester.makeconftest(
        fixture_source
        + """
import urllib.request
def fake_transport(*args, **kwargs):
    raise OSError("Synthetic fallback")
urllib.request.urlopen = fake_transport
"""
    )
    pytester.makepyfile(
        test_community_telemetry_guard_probe="""
import threading
import urllib.request
from unittest.mock import patch

def test_swallowed_error():
    try:
        urllib.request.urlopen("https://offline-fixture.invalid/events")
    except OSError:
        pass

def test_swallowed_background_error():
    worker = threading.Thread(target=test_swallowed_error, name="ai-dev-community-autoflush")
    worker.start()

def test_explicit_transport_double():
    with patch("urllib.request.urlopen", return_value="fixture") as send:
        assert urllib.request.urlopen("https://offline-fixture.invalid/events") == "fixture"
        send.assert_called_once()
"""
    )
    result = pytester.runpytest_subprocess("-q", "-o", "addopts=")
    result.assert_outcomes(passed=3, errors=2)
    result.stdout.fnmatch_lines(["*1 unmocked HTTP attempt(s); use an explicit transport double*"])


def test_guard_covers_unrelated_unit_files_and_limits_loopback_exceptions(
    pytester: pytest.Pytester,
) -> None:
    fixture_source = Path(__file__).with_name("conftest.py").read_text(encoding="utf-8")
    pytester.makeconftest(
        fixture_source
        + """
import urllib.request
def fake_transport(*args, **kwargs):
    # Never open a socket, even when the guard is missing.
    return "synthetic transport"
urllib.request.urlopen = fake_transport
"""
    )
    pytester.makepyfile(
        test_ordinary_application="""
import urllib.request
def test_unexpected_request():
    try:
        urllib.request.urlopen("https://offline-fixture.invalid/events")
    except OSError:
        pass
""",
        test_community_telemetry_cli="""
import urllib.request
def test_cli_telemetry_sharing_flush_with_mock_collector():
    assert urllib.request.urlopen("http://127.0.0.1:12345/events") == "synthetic transport"
    try:
        urllib.request.urlopen(urllib.request.Request("https://offline-fixture.invalid/events"))
    except OSError:
        pass
""",
        test_integrations_dashboard="""
import urllib.request
def test_dashboard_http_is_loopback_read_only():
    assert urllib.request.urlopen("http://127.0.0.1:12345/") == "synthetic transport"
""",
    )
    result = pytester.runpytest_subprocess("-q", "-o", "addopts=")
    result.assert_outcomes(passed=3, errors=2)
    result.stdout.fnmatch_lines(
        ["*1 unmocked HTTP attempt(s); use an explicit transport double*"] * 2
    )
