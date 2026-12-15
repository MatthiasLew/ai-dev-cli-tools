import ast
import json
from pathlib import Path

import pytest

from ai_dev_tools.cli import main
from ai_dev_tools.runners.test_quality_review import MAX_FILE_BYTES


def test_review_pinpoints_real_patterns_without_import(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "test_examples.py"
    path.write_text(
        "import pytest as pt\n"
        "raise RuntimeError('must never be imported')\n"
        "def test_literals():\n"
        "    assert True\n"
        "    assert 'x' == 'x'\n"
        "def test_broad():\n"
        "    with pt.raises((ValueError, Exception)):\n"
        "        raise ValueError\n"
        "def test_draft():\n"
        "    value = 2\n",
        encoding="utf-8",
    )
    assert main(["--json", "test-quality-review", str(path)]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["tests_run"] == 0
    assert [(h["line"], h["test"], h["code"]) for h in data["hints"]] == [
        (4, "test_literals", "TAUTOLOGICAL_ASSERT"),
        (5, "test_literals", "TAUTOLOGICAL_ASSERT"),
        (7, "test_broad", "BROAD_RAISES"),
        (9, "test_draft", "NO_OBSERVABLE_ASSERT_HEURISTIC"),
    ]
    assert all(h["file"] == str(path) and h["repair"] for h in data["hints"])
    assert main(["test-quality-review", str(path)]) == 0
    assert "No tests executed" in capsys.readouterr().out


def test_good_file_skips_fixtures_strings_nested_helpers_and_specific_raises(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "test_good.py"
    path.write_text(
        "from pytest import fixture as setup, raises as check_error\n"
        "@setup\n"
        "def test_data():\n"
        "    assert True\n"
        "    return {'ok': 1}\n"
        "def test_value(test_data):\n"
        "    '''assert True; with pytest.raises(Exception):'''\n"
        "    def helper():\n"
        "        assert True\n"
        "    assert test_data['ok'] == 1\n"
        "def test_specific_error():\n"
        "    with check_error(ValueError):\n"
        "        int('not an integer')\n"
        "class TestDelegated:\n"
        "    def test_helper(self):\n"
        "        assert_contract()\n",
        encoding="utf-8",
    )
    assert main(["--json", "test-quality-review", str(path)]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["test_count"] == 3
    assert data["hints"] == []


def test_companion_keeps_original_and_uses_supplied_expectation(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "test_recovery.py"
    before = b"def test_report_write_error():\n    assert True\n"
    source.write_bytes(before)
    contract = tmp_path / "report.json"
    contract.write_text(
        json.dumps(
            {
                "scenario": "Report recovery",
                "cases": [
                    {
                        "name": "blocked output",
                        "kind": "boundary",
                        "input": "fast",
                        "expected": {"exit": 1, "reason": "CHECK_REPORT_WRITE_FAILED"},
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    assert main(["--json", "test-quality-review", str(source), "--contract", str(contract)]) == 0
    data = json.loads(capsys.readouterr().out)
    body = ast.parse(data["companion_pytest"])
    assign = next(n for n in body.body if isinstance(n, ast.Assign))
    assert isinstance(assign.value, ast.Call) and isinstance(assign.value.args[0], ast.Constant)
    literal = assign.value.args[0].value
    assert isinstance(literal, str)
    cases = json.loads(literal)
    assert cases[0]["expected"] == {"exit": 1, "reason": "CHECK_REPORT_WRITE_FAILED"}
    assert source.read_bytes() == before


def test_review_rejects_invalid_and_oversized_source(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "test_bad.py"
    for raw, message in [
        (b"def test_syntax(\n", "line 1"),
        (b" " * (MAX_FILE_BYTES + 1), "exceeds"),
    ]:
        source.write_bytes(raw)
        assert main(["--json", "test-quality-review", str(source)]) == 2
        data = json.loads(capsys.readouterr().out)
        assert data["status"] == "invalid_input"
        assert message in data["error"]
