import json
from pathlib import Path

import pytest

from ai_dev_tools.cli import main
from ai_dev_tools.runners.test_quality import MAX_BYTES


def _write(path: Path, cases: list[dict[str, object]]) -> Path:
    path.write_text(json.dumps({"scenario": "Clamp an integer", "cases": cases}), encoding="utf-8")
    return path


def test_plan_keeps_explicit_expected_values(tmp_path: Path, capsys, monkeypatch) -> None:
    from ai_dev_tools import community

    def unexpected_call() -> None:
        pytest.fail("test-quality must not start telemetry")

    monkeypatch.setattr(community, "start_background_autoflush", unexpected_call)
    contract = _write(
        tmp_path / "contract.json",
        [
            {"name": "zero is retained", "kind": "boundary", "input": 0, "expected": None},
            {"name": "negative", "kind": "error", "input": -1, "expected_error": "ValueError"},
        ],
    )
    assert main(["--json", "test-quality", str(contract)]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["status"] == "plan_only"
    assert plan["tests_run"] == 0
    assert plan["cases"][0]["input"] == 0
    assert plan["cases"][0]["expected"] is None
    assert plan["cases"][1]["expected_error"] == "ValueError"
    assert plan["missing_case_kinds"] == ["normal"]
    assert main(["test-quality", str(contract)]) == 0
    result = capsys.readouterr().out
    assert "No tests executed." in result
    assert 'expected_error: "ValueError"' in result
    assert list(tmp_path.iterdir()) == [contract]


@pytest.mark.parametrize(
    ("contents", "message"),
    [
        (b"\xff", "UTF-8"),
        (b'{"scenario":"x","scenario":"y","cases":[]}', "unique"),
        (b'{"scenario":"x","cases":[{"name":"x","kind":"normal","input":0}]}', "outcome"),
        (
            b'{"scenario":"x","cases":[{"name":"x","kind":"error","input":0,"expected":0}]}',
            "expected_error",
        ),
        (
            b'{"scenario":"x","cases":[{"name":"x","kind":"normal","input":1e999,"expected":0}]}',
            "finite",
        ),
        (b"[" * 16 + b"0" + b"]" * 16, "nesting"),
        (b" " * (MAX_BYTES + 1), "exceeds"),
    ],
)
def test_bad_contract(tmp_path: Path, capsys, contents: bytes, message: str) -> None:
    path = tmp_path / "contract.json"
    path.write_bytes(contents)
    assert main(["--json", "test-quality", str(path)]) == 2
    output = capsys.readouterr()
    assert output.err == ""
    payload = json.loads(output.out)
    assert payload["status"] == "invalid_contract"
    assert message in payload["error"]


def test_missing_contract(tmp_path: Path, capsys) -> None:
    assert main(["test-quality", str(tmp_path / "missing.json")]) == 2
    output = capsys.readouterr()
    assert not output.out
    assert "readable regular file" in output.err
