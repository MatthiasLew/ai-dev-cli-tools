"""Plan tests from explicit local behavior contracts without running them."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

MAX_BYTES = 16_384
MAX_CASES = 24
MAX_DEPTH = 12
KINDS = ("normal", "boundary", "error")


class ContractError(ValueError):
    """The input does not match the test contract."""


def _pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ContractError("JSON object keys must be unique")
        result[key] = value
    return result


def _reject_constant(_value: str) -> None:
    raise ContractError("JSON numbers must be finite")


def _validate_tree(value: Any, depth: int = 0) -> None:
    if depth > MAX_DEPTH:
        raise ContractError(f"JSON nesting must not exceed {MAX_DEPTH}")
    if isinstance(value, float) and not math.isfinite(value):
        raise ContractError("JSON numbers must be finite")
    if isinstance(value, dict):
        for item in value.values():
            _validate_tree(item, depth + 1)
    if isinstance(value, list):
        for item in value:
            _validate_tree(item, depth + 1)


def _label(value: Any, field: str, limit: int = 120) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ContractError(f"{field} must be a non-empty string of at most {limit} characters")
    return value.strip()


def _rows(value: Any, label: str, keys: set[str], minimum: int) -> list[dict[str, Any]]:
    if not isinstance(value, list) or not minimum <= len(value) <= MAX_CASES:
        raise ContractError(f"{label} must have {minimum} to {MAX_CASES} entries")
    rows: list[dict[str, Any]] = []
    names: set[str] = set()
    for i, row in enumerate(value, start=1):
        if not isinstance(row, dict) or set(row) != keys:
            required = ", ".join(sorted(keys))
            raise ContractError(f"{label} entry {i} requires exactly: {required}")
        name = _label(row["name"], f"{label} entry {i} name")
        if name in names:
            raise ContractError(f"{label} entry names must be unique")
        names.add(name)
        rows.append({**row, "name": name})
    return rows


def _extended_plan(data: dict[str, Any]) -> dict[str, Any]:
    scenario = _label(data["scenario"], "scenario")
    base = {"status": "plan_only", "scenario": scenario, "tests_run": 0}
    if "steps" in data:
        steps = _rows(
            data["steps"],
            "steps",
            {"name", "action", "input", "expected_output", "expected_state"},
            2,
        )
        for step in steps:
            step["action"] = _label(step["action"], "step action")
        return {
            **base,
            "type": "integration",
            "steps": steps,
            "assertion": "Assert output and state after each step on one isolated adapter.",
        }
    prop = data["property"]
    if not isinstance(prop, dict) or set(prop) != {"relation", "samples"}:
        raise ContractError("property requires exactly relation and samples")
    if prop["relation"] != "idempotent":
        raise ContractError("supported property relation: idempotent")
    samples = _rows(prop["samples"], "samples", {"name", "input", "expected"}, 2)
    return {
        **base,
        "type": "property",
        "relation": "idempotent",
        "samples": samples,
        "assertion": "Assert the first output and that a second application changes nothing.",
        "scope": "Explicit deterministic samples only; no fuzzing or general proof.",
    }


def load_contract(path: Path) -> dict[str, Any]:
    if str(path).startswith(("\\\\", "//")):
        raise ContractError("use a local contract file, not a network path")
    try:
        if not path.is_file():
            raise ContractError("contract must be a readable regular file")
        with path.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
    except OSError as exc:
        raise ContractError("could not read the contract file") from exc
    if len(raw) > MAX_BYTES:
        raise ContractError(f"contract exceeds {MAX_BYTES} bytes")
    try:
        data = json.loads(
            raw.decode("utf-8"), object_pairs_hook=_pairs, parse_constant=_reject_constant
        )
    except ContractError:
        raise
    except (ValueError, RecursionError) as exc:
        raise ContractError("contract must contain valid UTF-8 JSON") from exc
    _validate_tree(data)
    if isinstance(data, dict) and set(data) in ({"scenario", "property"}, {"scenario", "steps"}):
        return _extended_plan(data)
    if not isinstance(data, dict) or set(data) != {"scenario", "cases"}:
        raise ContractError("require scenario and exactly one of cases, property or steps")
    scenario = _label(data["scenario"], "scenario")
    if not isinstance(data["cases"], list) or not 1 <= len(data["cases"]) <= MAX_CASES:
        raise ContractError(f"cases must be a list with 1 to {MAX_CASES} entries")
    cases: list[dict[str, Any]] = []
    names: set[str] = set()
    for i, case in enumerate(data["cases"], start=1):
        field = f"case {i}"
        if not isinstance(case, dict) or not {"name", "kind", "input"} <= set(case):
            raise ContractError(f"{field} requires name, kind and input")
        name = _label(case["name"], f"{field} name")
        if name in names:
            raise ContractError("case names must be unique")
        names.add(name)
        kind = case["kind"]
        if kind not in KINDS:
            raise ContractError(f"{field} kind must be normal, boundary or error")
        expected_key = "expected_error" if kind == "error" else "expected"
        if set(case) != {"name", "kind", "input", expected_key}:
            raise ContractError(f"{field} must specify exactly one outcome: {expected_key}")
        outcome = case[expected_key]
        if kind == "error":
            outcome = _label(outcome, f"{field} expected_error", limit=160)
        cases.append(
            {
                "name": name,
                "kind": kind,
                "input": case["input"],
                expected_key: outcome,
                "assertion": (
                    "Assert the documented error type or code, not just any failure."
                    if kind == "error"
                    else "Assert the returned value equals the expected value from the contract."
                ),
            }
        )
    missing = [kind for kind in KINDS if not any(case["kind"] == kind for case in cases)]
    advice = {
        "normal": "Add a typical input with an independently specified expected result.",
        "boundary": "Add a documented limit and, where meaningful, a value next to it.",
        "error": "Add a documented invalid input and the expected error type or code.",
    }
    return {
        "status": "plan_only",
        "scenario": scenario,
        "cases": cases,
        "missing_case_kinds": missing,
        "suggestions": [advice[kind] for kind in missing],
        "tests_run": 0,
    }


def _render_extended(plan: dict[str, Any]) -> str:
    fields = "samples" if plan["type"] == "property" else "steps"
    lines = [
        f"Test plan ({plan['type']}): {json.dumps(plan['scenario'])}",
        "No tests executed.",
        plan["assertion"],
    ]
    if plan["type"] == "property":
        lines.append(plan["scope"])
    for i, row in enumerate(plan[fields], start=1):
        lines.append(f"{i}. {json.dumps(row['name'])}")
        lines.extend(
            f"   {key}: {json.dumps(value, sort_keys=True)}"
            for key, value in row.items()
            if key != "name"
        )
    return "\n".join(lines)


def _template_data(rows: list[dict[str, Any]]) -> str:
    serialized = json.dumps(rows, ensure_ascii=True, sort_keys=True)
    literal_lines = "\n".join(
        f"    {serialized[i : i + 72]!r}" for i in range(0, len(serialized), 72)
    )
    return "# Generated template: adapt the placeholder before running.\nimport json\n\n" + (
        f"import pytest\n\n_DATA = json.loads(\n{literal_lines}\n)\n"
    )


def _render_extended_pytest(plan: dict[str, Any]) -> str:
    if plan["type"] == "property":
        return (
            _template_data(plan["samples"])
            + """

def invoke_subject(input_data):
    pytest.fail("TODO: connect the documented deterministic operation")


@pytest.mark.parametrize("sample", _DATA, ids=[sample["name"] for sample in _DATA])
def test_idempotence(sample):
    first = invoke_subject(sample["input"])
    assert first == sample["expected"]
    # Preserve the first result before the second call can mutate its input.
    first_snapshot = json.dumps(first, sort_keys=True, allow_nan=False)
    second = invoke_subject(first)
    assert json.dumps(second, sort_keys=True, allow_nan=False) == first_snapshot
"""
        )
    return (
        _template_data(plan["steps"])
        + """

@pytest.fixture
def subject_adapter():
    pytest.fail("TODO: supply a fresh adapter with step(action, input_data) and snapshot()")


def test_workflow(subject_adapter):
    for step in _DATA:
        # The adapter explicitly maps action labels to trusted operations.
        actual = subject_adapter.step(step["action"], step["input"])
        assert actual == step["expected_output"], step["name"]
        assert subject_adapter.snapshot() == step["expected_state"], step["name"]
"""
    )


def render_plan(plan: dict[str, Any]) -> str:
    if "type" in plan:
        return _render_extended(plan)
    lines = [f"Test plan: {json.dumps(plan['scenario'])}", "No tests executed."]
    for index, case in enumerate(plan["cases"], start=1):
        label = "expected_error" if case["kind"] == "error" else "expected"
        lines.extend(
            (
                f"{index}. [{case['kind']}] {json.dumps(case['name'])}",
                f"   Input: {json.dumps(case['input'], sort_keys=True)}",
                f"   {label}: {json.dumps(case[label], sort_keys=True)}",
                f"   {case['assertion']}",
            )
        )
    lines.extend(f"Suggested: {suggestion}" for suggestion in plan["suggestions"])
    return "\n".join(lines)


def render_pytest(plan: dict[str, Any]) -> str:
    """Render fixed pytest code with the user contract inserted only as JSON data."""
    if "type" in plan:
        return _render_extended_pytest(plan)
    serialized = json.dumps(plan["cases"], ensure_ascii=True, sort_keys=True)
    literal_lines = "\n".join(
        f"    {serialized[i : i + 72]!r}" for i in range(0, len(serialized), 72)
    )
    return (
        """\
# Generated template: adapt the two functions before running these tests.
import json

import pytest

_CASES = json.loads(
"""
        + literal_lines
        + """
)


def invoke_subject(input_data):
    pytest.fail("TODO: adapt invoke_subject to call the real implementation")


def expected_error_type(description):
    pytest.fail("TODO: map expected_error to a specific documented exception type")


@pytest.mark.parametrize("case", _CASES, ids=[case["name"] for case in _CASES])
def test_contract(case):
    if case["kind"] == "error":
        expected_type = expected_error_type(case["expected_error"])
        if expected_type in (Exception, BaseException):
            pytest.fail("Use a specific documented exception, not Exception/BaseException")
        with pytest.raises(expected_type):
            invoke_subject(case["input"])
    else:
        assert invoke_subject(case["input"]) == case["expected"]
"""
    )
