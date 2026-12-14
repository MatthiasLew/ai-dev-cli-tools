import ast
import json
from pathlib import Path

import pytest

from ai_dev_tools.cli import main
from ai_dev_tools.runners.test_quality import MAX_BYTES


def _write(path: Path, cases: list[dict[str, object]]) -> Path:
    path.write_text(json.dumps({"scenario": "Clamp an integer", "cases": cases}), encoding="utf-8")
    return path


def test_plan_keeps_explicit_expected_values(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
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
def test_bad_contract(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], contents: bytes, message: str
) -> None:
    path = tmp_path / "contract.json"
    path.write_bytes(contents)
    assert main(["--json", "test-quality", str(path)]) == 2
    output = capsys.readouterr()
    assert output.err == ""
    payload = json.loads(output.out)
    assert payload["status"] == "invalid_contract"
    assert message in payload["error"]


def test_missing_contract(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["test-quality", str(tmp_path / "missing.json")]) == 2
    output = capsys.readouterr()
    assert not output.out
    assert "readable regular file" in output.err


def test_pytest_template_is_syntax_valid_and_user_strings_stay_in_data(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    marker = '"""\\nimport untrusted_marker\\n#'
    contract = _write(
        tmp_path / "contract.json",
        [
            {"name": marker, "kind": "normal", "input": marker, "expected": None},
            {"name": "error", "kind": "error", "input": -1, "expected_error": "invalid value"},
        ],
    )
    assert main(["test-quality", str(contract), "--format", "pytest"]) == 0
    template = capsys.readouterr().out
    tree = ast.parse(template)
    imports = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    assert imports == {"json", "pytest"}
    assignment = next(node for node in tree.body if isinstance(node, ast.Assign))
    assert isinstance(assignment.value, ast.Call)
    literal = assignment.value.args[0]
    assert isinstance(literal, ast.Constant)
    value = literal.value
    assert isinstance(value, str)
    cases = json.loads(value)
    assert cases[0]["name"] == cases[0]["input"] == marker
    assert cases[1]["expected_error"] == "invalid value"
    assert "pytest.raises(expected_type)" in template
    assert "TODO: map expected_error" in template
    assert "skip(" not in template
    assert main(["--json", "test-quality", str(contract), "--format", "pytest"]) == 2
    assert json.loads(capsys.readouterr().out)["status"] == "invalid_format"


@pytest.mark.parametrize(
    ("key", "body", "assertion"),
    [
        (
            "property",
            {
                "relation": "idempotent",
                "samples": [
                    {"name": "a", "input": " A ", "expected": "a"},
                    {"name": "b", "input": " B ", "expected": "b"},
                ],
            },
            "test_idempotence",
        ),
        (
            "steps",
            [
                {
                    "name": "first",
                    "action": "append",
                    "input": 1,
                    "expected_output": 1,
                    "expected_state": [1],
                },
                {
                    "name": "second",
                    "action": "append",
                    "input": 2,
                    "expected_output": 2,
                    "expected_state": [1, 2],
                },
            ],
            "test_workflow",
        ),
    ],
)
def test_extended_contract_command(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], key: str, body: object, assertion: str
) -> None:
    path = tmp_path / "extended.json"
    path.write_text(json.dumps({"scenario": "extended", key: body}), encoding="utf-8")
    assert main(["--json", "test-quality", str(path)]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["type"] == ("property" if key == "property" else "integration")
    assert plan["tests_run"] == 0
    assert main(["test-quality", str(path)]) == 0
    assert "No tests executed" in capsys.readouterr().out
    assert main(["test-quality", str(path), "--format", "pytest"]) == 0
    tree = ast.parse(capsys.readouterr().out)
    assert any(isinstance(n, ast.FunctionDef) and n.name == assertion for n in tree.body)


@pytest.mark.parametrize(
    ("contract", "error"),
    [
        ({"property": {"relation": "eval()", "samples": []}}, "idempotent"),
        ({"property": {"relation": "idempotent", "samples": []}}, "2 to 24"),
        ({"steps": [{}, {}]}, "expected_state"),
        (
            {
                "steps": [
                    {
                        "name": "one",
                        "action": "x",
                        "input": None,
                        "expected_output": 1,
                        "expected_state": 1,
                    },
                    {
                        "name": "one",
                        "action": "y",
                        "input": None,
                        "expected_output": 2,
                        "expected_state": 2,
                    },
                ]
            },
            "unique",
        ),
        ({"cases": [], "steps": []}, "exactly one"),
    ],
)
def test_extended_contract_rejection(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], contract: dict[str, object], error: str
) -> None:
    path = tmp_path / "invalid.json"
    path.write_text(json.dumps({"scenario": "invalid", **contract}), encoding="utf-8")
    assert main(["--json", "test-quality", str(path)]) == 2
    assert error in json.loads(capsys.readouterr().out)["error"]
