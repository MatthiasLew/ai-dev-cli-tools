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
    if not isinstance(data, dict) or set(data) != {"scenario", "cases"}:
        raise ContractError("top-level keys must be exactly scenario and cases")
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


def render_plan(plan: dict[str, Any]) -> str:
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
