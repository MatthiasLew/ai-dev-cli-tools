"""Bounded AST hints for explicitly selected pytest source files."""

from __future__ import annotations

import ast
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from ai_dev_tools.runners.test_quality import ContractError, load_contract, render_pytest

MAX_FILE_BYTES = 32_768
MAX_NODES = 12_000
MAX_HINTS = 100
TestFunction = ast.FunctionDef | ast.AsyncFunctionDef


def _walk_body(function: TestFunction) -> Iterator[ast.AST]:
    pending: list[ast.AST] = list(reversed(function.body))
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        yield node
        pending.extend(reversed(list(ast.iter_child_nodes(node))))


def _test_functions(module: ast.Module) -> Iterator[TestFunction]:
    for node in module.body:
        candidates = (
            node.body if isinstance(node, ast.ClassDef) and node.name.startswith("Test") else [node]
        )
        for candidate in candidates:
            if (
                isinstance(candidate, (ast.FunctionDef, ast.AsyncFunctionDef))
                and candidate.name.startswith("test_")
                and not _fixture(candidate)
            ):
                yield candidate


def _fixture(function: TestFunction) -> bool:
    for expr in function.decorator_list:
        decorator = expr.func if isinstance(expr, ast.Call) else expr
        if isinstance(decorator, ast.Name) and decorator.id == "fixture":
            return True
        if isinstance(decorator, ast.Attribute) and decorator.attr == "fixture":
            return True
    return False


def _parse_source(path: Path) -> ast.Module:
    if str(path).startswith(("\\\\", "//")) or path.suffix.lower() != ".py":
        raise ContractError("specify a local .py pytest file")
    try:
        if not path.is_file():
            raise ContractError("test source must be a readable regular file")
        with path.open("rb") as stream:
            raw = stream.read(MAX_FILE_BYTES + 1)
    except OSError as exc:
        raise ContractError("could not read test source") from exc
    if len(raw) > MAX_FILE_BYTES:
        raise ContractError(f"test source exceeds {MAX_FILE_BYTES} bytes")
    try:
        module = ast.parse(raw)
        for i, _node in enumerate(ast.walk(module), start=1):
            if i > MAX_NODES:
                raise ContractError(f"test source exceeds {MAX_NODES} AST nodes")
    except (SyntaxError, ValueError, RecursionError) as exc:
        if isinstance(exc, ContractError):
            raise
        if isinstance(exc, SyntaxError) and exc.lineno:
            raise ContractError(f"invalid Python source at line {exc.lineno}") from exc
        raise ContractError("could not parse Python test source") from exc
    return module


def _pytest_aliases(module: ast.Module) -> tuple[set[str], set[str], set[str]]:
    modules: set[str] = set()
    raises: set[str] = set()
    fixtures: set[str] = set()
    for node in module.body:
        if isinstance(node, ast.Import):
            modules.update(a.asname or a.name for a in node.names if a.name == "pytest")
        if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module == "pytest":
            raises.update(a.asname or a.name for a in node.names if a.name == "raises")
            fixtures.update(a.asname or a.name for a in node.names if a.name == "fixture")
    # Conservative: ignore names possibly rebound anywhere in the test file.
    rebound = {
        n.id for n in ast.walk(module) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
    }
    rebound.update(n.arg for n in ast.walk(module) if isinstance(n, ast.arg))
    rebound.update(
        n.name
        for n in ast.walk(module)
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
    )
    return modules - rebound, raises - rebound, fixtures - rebound


def _is_broad_raises(node: ast.Call, modules: set[str], aliases: set[str]) -> bool:
    func = node.func
    found = (isinstance(func, ast.Name) and func.id in aliases) or (
        isinstance(func, ast.Attribute)
        and func.attr == "raises"
        and isinstance(func.value, ast.Name)
        and func.value.id in modules
    )
    if not found or not node.args:
        return False
    first = node.args[0]
    types = first.elts if isinstance(first, ast.Tuple) else [first]
    return any(
        isinstance(item, ast.Name) and item.id in {"Exception", "BaseException"} for item in types
    )


def _tautology(expr: ast.expr) -> str | None:
    if isinstance(expr, ast.Constant) and expr.value is True:
        return "assert True"
    if (
        isinstance(expr, ast.Compare)
        and len(expr.ops) == 1
        and isinstance(expr.ops[0], (ast.Eq, ast.Is))
    ):
        left, right = expr.left, expr.comparators[0]
        if (
            isinstance(left, ast.Constant)
            and isinstance(right, ast.Constant)
            and type(left.value) is type(right.value)
            and left.value == right.value
            and (isinstance(expr.ops[0], ast.Eq) or left.value is None or type(left.value) is bool)
        ):
            return "assert compares identical literals"
    return None


def review_tests(path: Path, contract: Path | None = None) -> dict[str, Any]:
    module = _parse_source(path)
    modules, aliases, fixtures = _pytest_aliases(module)
    hints: list[dict[str, Any]] = []
    test_count = 0

    def add(function: TestFunction, line: int, code: str, evidence: str, repair: str) -> None:
        hints.append(
            {
                "file": str(path),
                "line": line,
                "test": function.name,
                "code": code,
                "evidence": evidence,
                "repair": repair,
            }
        )

    for function in _test_functions(module):
        if any(
            isinstance(d, ast.Name)
            and d.id in fixtures
            or isinstance(d, ast.Call)
            and isinstance(d.func, ast.Name)
            and d.func.id in fixtures
            for d in function.decorator_list
        ):
            continue
        test_count += 1
        nodes = list(_walk_body(function))
        for node in nodes:
            if isinstance(node, ast.Assert):
                evidence = _tautology(node.test)
                if evidence:
                    add(
                        function,
                        node.lineno,
                        "TAUTOLOGICAL_ASSERT",
                        evidence,
                        "Assert a result or state against an expectation taken from the contract.",
                    )
            elif isinstance(node, ast.Call) and _is_broad_raises(node, modules, aliases):
                add(
                    function,
                    node.lineno,
                    "BROAD_RAISES",
                    "pytest.raises(Exception or BaseException)",
                    "Assert the specific documented exception type; check error details if stable.",
                )
        if not any(
            isinstance(n, (ast.Assert, ast.Call, ast.Raise, ast.Await, ast.With, ast.AsyncWith))
            for n in nodes
        ):
            add(
                function,
                function.lineno,
                "NO_OBSERVABLE_ASSERT_HEURISTIC",
                "No assertion or delegated check is visible in the test body.",
                "Check fixture side effects and intent, then assert the observable behavior.",
            )
    result: dict[str, Any] = {
        "status": "static_review_only",
        "file": str(path),
        "test_count": test_count,
        "tests_run": 0,
        "hints": hints[:MAX_HINTS],
        "hints_omitted": max(0, len(hints) - MAX_HINTS),
    }
    if contract is not None:
        result["companion_pytest"] = render_pytest(load_contract(contract))
    return result


def render_review(result: dict[str, Any]) -> str:
    lines = [
        f"Static review: {json.dumps(result['file'])}",
        f"Test functions: {result['test_count']}. No tests executed.",
    ]
    if not result["hints"]:
        lines.append("No supported patterns found; this is not a correctness verdict.")
    for hint in result["hints"]:
        lines.extend(
            (
                f"{hint['line']} {json.dumps(hint['test'])}: {hint['code']} - {hint['evidence']}",
                f"  Improve: {hint['repair']}",
            )
        )
    if result["hints_omitted"]:
        lines.append(f"Additional hints omitted: {result['hints_omitted']}")
    if "companion_pytest" in result:
        lines.extend(
            ("", "Companion pytest template (adapt separately):", result["companion_pytest"])
        )
    return "\n".join(lines)
