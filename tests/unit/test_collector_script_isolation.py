"""The standalone collector E2E must use its selected synthetic service."""

from pathlib import Path
from unittest.mock import Mock

import pytest

from ai_dev_tools.community import service
from ai_dev_tools.community.config import load_community_config, save_community_config
from ai_dev_tools.community.queue import queue_size
from ai_dev_tools.community.transport import UploadResult
from scripts import test_collector_postgres_e2e as script


def test_collector_script_manual_delivery_ignores_ambient_endpoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AI_DEV_COMMUNITY_TELEMETRY_ENDPOINT", "https://fixture.invalid/events")
    monkeypatch.setenv("AI_DEV_COMMUNITY_TELEMETRY_NO_AUTO_FLUSH", "")
    monkeypatch.setattr(
        "scripts.test_collector_postgres_e2e.tempfile.mkdtemp",
        lambda **_: str(tmp_path / "synthetic"),
    )
    target = "http://127.0.0.1:12345/v1/events"
    monkeypatch.setattr(script, "EVENTS_ENDPOINT", target)
    monkeypatch.setattr(script, "create_engine", Mock())
    monkeypatch.setattr(script, "sessionmaker", Mock())
    send = Mock(return_value=UploadResult(success=True))
    monkeypatch.setattr(service, "send_event", send)

    class ProbeComplete(Exception):
        pass

    def fake_http(*args: object, **kwargs: object) -> None:
        save_community_config("research", endpoint=target)
        assert load_community_config().endpoint == target
        service.record_provider_usage_event(client="cursor", model="gpt-4o", input_tokens=10)
        service.wait_for_autoflush(timeout=1.0)
        send.assert_not_called()
        assert queue_size() == 1
        report = service.flush_telemetry()
        assert report.summary["delivered"] == 1
        assert send.call_count == 1
        assert send.call_args.args[0] == target
        assert queue_size() == 0
        raise ProbeComplete

    monkeypatch.setattr(script, "_http_request", fake_http)
    with pytest.raises(ProbeComplete):
        script.main()
