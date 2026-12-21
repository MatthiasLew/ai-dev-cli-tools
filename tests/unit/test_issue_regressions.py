from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from threading import Event

import pytest

from ai_dev_tools.context.builder import build_context
from ai_dev_tools.context.models import ContextOptions
from ai_dev_tools.models.report import Report, Status
from ai_dev_tools.parsers.logs import parse_tool_output
from ai_dev_tools.runners.check import _tasks_for_mode, run_check
from ai_dev_tools.runners.check_models import ChangedSelection, CheckTask
from ai_dev_tools.runners.check_selection import _commands_for_selected_tests
from ai_dev_tools.runners.finish import _blocking_reasons
from ai_dev_tools.utils.subprocess import run_command


@pytest.mark.parametrize("prefix", ["ℹ", "#"])
@pytest.mark.parametrize("failed", [0, 1])
def test_node_summaries(prefix: str, failed: int) -> None:
    output = "✔ content deletion is recoverable (1ms)\n" + "\n".join(
        f"{prefix} {key} {value}"
        for key, value in {
            "tests": 18,
            "pass": 18 - failed,
            "fail": failed,
            "skipped": 0,
            "duration_ms": 123,
        }.items()
    )
    parsed = parse_tool_output("npm test", output, failed)
    assert parsed["parser"] == "node-test"
    assert parsed["tests_total"] == 18
    assert parsed["passed"] == 18 - failed
    assert parsed["failed"] == failed
    assert parsed["status"] == ("failed" if failed else "success")
    assert parse_tool_output("npm test", output, 2)["status"] == "failed"


def test_numeric_error_counts_survive_summary() -> None:
    parsed = parse_tool_output("pytest", "1 passed, 2 errors", 0)
    assert parsed["errors"] == 2
    assert parsed["tests_total"] == 3
    assert parsed["status"] == "failed"


@pytest.mark.parametrize(
    "passing_line",
    [
        "✔ storage failure rolls back (1ms)",
        "? storage failure rolls back (1ms)",
        "  ✔ ignores FAILED tests/x.py - example (1ms)",
    ],
)
def test_node_passing_case_is_not_failure_evidence(passing_line: str) -> None:
    output = f"{passing_line}\nℹ tests 1\nℹ pass 1\nℹ fail 0\nℹ skipped 0\n"
    parsed = parse_tool_output("npm test", output, 0)

    assert parsed["parser"] == "node-test"
    assert parsed["status"] == "success"
    assert parsed["passed"] == 1
    assert parsed["failed"] == 0
    assert parsed["line_count"] == 5
    assert parsed["first_failure"] is None
    assert parsed["first_failure_reason"] is None


def test_node_tap_subtest_descriptions_are_not_failure_evidence() -> None:
    output = (
        "TAP version 13\n# Subtest: storage failure rolls back\n"
        "ok 1 - storage failure rolls back\n1..1\n# tests 1\n# pass 1\n# fail 0\n"
    )
    parsed = parse_tool_output("node --test", output)

    assert parsed["status"] == "success"
    assert parsed["first_failure"] is None
    assert parsed["first_failure_reason"] is None


@pytest.mark.parametrize(
    ("failure_line", "exit_code", "failures"),
    [
        ("✖ writes a record (1ms)", 1, 1),
        ("not ok 2 - writes a record", 1, 1),
        ("Error: process terminated", 2, 0),
    ],
)
def test_node_reports_real_failures_after_passing_case(
    failure_line: str, exit_code: int, failures: int
) -> None:
    output = (
        f"✔ handles storage failure (1ms)\n{failure_line}\n"
        f"ℹ tests {1 + failures}\nℹ pass 1\nℹ fail {failures}\nℹ skipped 0\n"
    )
    parsed = parse_tool_output("npm test", output, exit_code)

    assert parsed["status"] == "failed"
    assert parsed["failed"] == failures
    assert parsed["first_failure_reason"] == failure_line


@pytest.mark.parametrize("extension", ["mjs", "cjs", "js", "unknown"])
def test_selected_tests_keep_broad_command(extension: str) -> None:
    plan = [CheckTask("npm test", "unit_tests", ["npm", "test"], "medium", "detected")]
    tests = [f"tests/example.test.{extension}"]
    commands = _commands_for_selected_tests(plan, tests)
    selection = ChangedSelection("changed_test_direct", "high", tests, tests, commands)
    assert [task.command for task in _tasks_for_mode(plan, "changed", selection)] == [
        ["npm", "test"]
    ]
    assert (
        _tasks_for_mode(
            plan, "changed", ChangedSelection("changed_test_direct", "high", tests, tests, [])
        )
        == plan
    )


def test_mixed_test_selection_does_not_send_javascript_to_pytest() -> None:
    commands = _commands_for_selected_tests([], ["tests/test_a.py", "tests/a.test.mjs"])
    assert commands[0][-1] == "tests/test_a.py"
    assert "tests/a.test.mjs" not in commands[0]
    assert commands[1] == ["npm", "test"]


def test_unrunnable_selected_tests_cannot_pass(tmp_path: Path) -> None:
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "a.unknown").write_text("test", encoding="utf-8")
    run_command(["git", "init"], tmp_path)
    report = run_check(tmp_path, mode="changed", use_cache=False)
    assert report.status == "failed"
    assert report.exit_code != 0
    assert report.summary["reason_code"] == "SELECTED_TESTS_NOT_RUNNABLE"


@pytest.mark.skipif(not shutil.which("node") or not shutil.which("npm"), reason="Node required")
@pytest.mark.parametrize("extension", ["mjs", "cjs"])
def test_changed_node_failure_is_executed(tmp_path: Path, extension: str) -> None:
    (tmp_path / "tests").mkdir()
    source = tmp_path / "tests" / f"example.test.{extension}"
    (tmp_path / "package.json").write_text(
        json.dumps({"scripts": {"test": f"node --test tests/example.test.{extension}"}}),
        encoding="utf-8",
    )
    source.write_text("", encoding="utf-8")
    for command in (
        ["git", "init"],
        ["git", "add", "."],
        [
            "git",
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.com",
            "commit",
            "-m",
            "fixture",
        ],
    ):
        assert run_command(command, tmp_path).exit_code == 0
    source.write_text("throw new Error('recoverable test failure');\n", encoding="utf-8")
    report = run_check(tmp_path, mode="changed", use_cache=False, retry_infra=0)
    assert report.status == "failed"
    assert report.exit_code != 0
    assert report.summary["changed_analysis"]["strategy"] == "changed_test_direct"
    assert report.summary["changed_analysis"]["selected_commands"] == [["npm", "test"]]


@pytest.mark.parametrize("git", [False, True])
@pytest.mark.parametrize("limit", [0, 100, 5000])
def test_context_keeps_source_and_measures_artifacts(tmp_path: Path, git: bool, limit: int) -> None:
    source = tmp_path / "scripts" / "main" / "main.gd"
    source.parent.mkdir(parents=True)
    source.write_text("extends Node\n" + "# Polish controls help\n" * 800, encoding="utf-8")
    if git:
        assert run_command(["git", "init"], tmp_path).exit_code == 0
    report = build_context(
        tmp_path,
        ContextOptions(
            task="Add Polish controls help to room menu",
            include=("scripts/main/main.gd",),
            retrieval="never",
            max_files=1,
            max_chars=limit,
        ),
    )
    selected = report.summary["selected_files"][0]
    assert selected["content"] == source.read_text(encoding="utf-8")[:limit]
    assert selected["truncated"] is True
    assert report.summary["budget"]["used_chars"] == limit
    assert report.summary["budget"]["scope"] == "source_and_diff_content"
    receipt = report.summary["token_accounting"]["savings_receipt"]["selection"]
    assert receipt["truncated"] is True
    assert receipt["content_truncated"] is True
    assert receipt["list_truncated"] is False
    md = (tmp_path / ".ai/context/context-latest.md").read_text(encoding="utf-8")
    text = (tmp_path / ".ai/context/context-latest.json").read_text(encoding="utf-8")
    assert report.summary["budget"]["markdown_chars"] == len(md)
    assert report.summary["budget"]["json_chars"] == len(text)
    assert json.loads(text)["summary"]["selected_files"][0]["content"] == selected["content"]
    if limit:
        assert "extends Node" in md
        assert md.index("extends Node") < md.index("## Token Accounting")
    else:
        assert selected["evidence_id"] in selected["expansion_command"]


def test_cancellable_command_drains_large_output(tmp_path: Path) -> None:
    result = run_command(
        [sys.executable, "-c", "import sys; sys.stdout.write('x' * 300000)"],
        tmp_path,
        timeout_seconds=5,
        cancel_event=Event(),
    )
    assert result.exit_code == 0
    assert len(result.stdout) == 300000


def test_timeout_preserves_partial_output(tmp_path: Path) -> None:
    result = run_command(
        [sys.executable, "-c", "import time; print('before timeout', flush=True); time.sleep(5)"],
        tmp_path,
        timeout_seconds=1,
    )
    assert result.timed_out
    assert "before timeout" in result.stdout


def test_explicit_include_keeps_priority_over_detected_files(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("wanted documentation", encoding="utf-8")
    (tmp_path / "main.py").write_text("print('entrypoint')", encoding="utf-8")
    report = build_context(
        tmp_path,
        ContextOptions(
            include=("README.md",),
            no_git=True,
            max_files=1,
            max_chars=100,
        ),
    )
    selected = report.summary["selected_files"]
    assert selected[0]["path"] == "README.md"
    assert selected[0]["reason"].startswith("included")


@pytest.mark.parametrize(
    "status", ["partial", "blocked", "environment_error", "invalid_configuration"]
)
def test_finish_rejects_incomplete_validation(tmp_path: Path, status: Status) -> None:
    git_report = Report(command="git inspect", project_root=tmp_path).finish()
    check_report = Report(command="check", project_root=tmp_path, status=status).finish()
    assert "required checks incomplete" in _blocking_reasons(
        git_report, check_report, [], ["app.py"]
    )


@pytest.mark.parametrize("cancelled", [False, True])
def test_cancellable_process_timeout_and_cancel(tmp_path: Path, cancelled: bool) -> None:
    event = Event()
    if cancelled:
        event.set()
    result = run_command(
        [sys.executable, "-c", "import time; time.sleep(5)"],
        tmp_path,
        timeout_seconds=1,
        cancel_event=event,
    )
    assert result.exit_code == (130 if cancelled else 124)
    assert result.cancelled is cancelled
    assert result.timed_out is (not cancelled)


def test_cancellable_missing_command(tmp_path: Path) -> None:
    result = run_command([str(tmp_path / "missing-command")], tmp_path, cancel_event=Event())
    assert result.exit_code == 127


@pytest.mark.parametrize("mutation", ["production", "move", "shared_fixture"])
def test_mixed_diff_catches_the_same_failure_as_full_suite(tmp_path: Path, mutation: str) -> None:
    (tmp_path / "tests").mkdir()
    (tmp_path / "pyproject.toml").write_text(
        "[tool.pytest.ini_options]\npythonpath = ['.']\n", encoding="utf-8"
    )
    (tmp_path / ".gitignore").write_text("__pycache__/\n", encoding="utf-8")
    source = tmp_path / "storage.py"
    source.write_text("def save():\n    return True\n", encoding="utf-8")
    fixture = tmp_path / "tests" / "conftest.py"
    fixture.write_text(
        "import pytest\nfrom storage import save\n\n"
        "@pytest.fixture\ndef saved():\n    return save()\n",
        encoding="utf-8",
    )
    relevant = tmp_path / "tests" / "test_storage.py"
    relevant.write_text("def test_save(saved):\n    assert saved\n", encoding="utf-8")
    unrelated = tmp_path / "tests" / "test_other.py"
    unrelated.write_text("def test_other():\n    assert True\n", encoding="utf-8")
    for command in (
        ["git", "init"],
        ["git", "add", "."],
        [
            "git",
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.com",
            "commit",
            "-m",
            "fixture",
        ],
    ):
        assert run_command(command, tmp_path).exit_code == 0
    assert run_check(tmp_path, mode="full", use_cache=False).status == "success"

    unrelated.write_text("def test_other():\n    assert 1 == 1\n", encoding="utf-8")
    if mutation == "shared_fixture":
        fixture.write_text(
            "import pytest\n\n@pytest.fixture\ndef saved():\n    return False\n", encoding="utf-8"
        )
    elif mutation == "move":
        assert run_command(["git", "mv", "storage.py", "old_storage.py"], tmp_path).exit_code == 0
        source.write_text("def save():\n    return False\n", encoding="utf-8")
    else:
        source.write_text("def save():\n    return False\n", encoding="utf-8")

    full = run_check(tmp_path, mode="full", use_cache=False)
    changed = run_check(tmp_path, mode="changed", use_cache=False)
    assert full.exit_code == changed.exit_code == 1
    assert full.summary["results"][0]["failed"] == changed.summary["results"][0]["failed"] == 1
    analysis = changed.summary["changed_analysis"]
    assert analysis["strategy"] == (
        "configuration_change" if mutation == "shared_fixture" else "mixed_changes"
    )
    assert analysis["confidence"] == "low"


def test_changed_python_support_file_runs_consumer_tests(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    tests = tmp_path / "tests"
    tests.mkdir()
    (tmp_path / "pyproject.toml").write_text(
        "[tool.pytest.ini_options]\npythonpath = ['.']\n", encoding="utf-8"
    )
    (tests / "__init__.py").touch()
    (tests / "support.py").write_text("def total():\n    return 11\n", encoding="utf-8")
    (tests / "test_checkout.py").write_text(
        "from tests.support import total\n\ndef test_checkout():\n    assert total() == 10\n",
        encoding="utf-8",
    )
    (tests / "test_unrelated.py").write_text(
        "def test_unrelated():\n    assert True\n", encoding="utf-8"
    )
    monkeypatch.setattr(
        "ai_dev_tools.runners.check.collect_changed_files",
        lambda _root: ["tests/support.py", "tests/test_unrelated.py"],
    )

    full = run_check(tmp_path, mode="full", use_cache=False)
    changed = run_check(tmp_path, mode="changed", use_cache=False)
    assert changed.exit_code == full.exit_code == 1
    assert changed.summary["results"][0]["failed"] == full.summary["results"][0]["failed"] == 1
    selection = changed.summary["changed_analysis"]
    assert selection["strategy"] == "configuration_change"
    assert selection["fallback_reason"] == "Python test support file changed: tests/support.py"


@pytest.mark.parametrize("location", ["worktree", "index", "upstream"])
def test_moved_python_source_does_not_select_only_the_matching_test(
    tmp_path: Path, location: str
) -> None:
    tests = tmp_path / "tests"
    tests.mkdir()
    (tmp_path / "pyproject.toml").write_text(
        "[tool.pytest.ini_options]\npythonpath = ['.']\n", encoding="utf-8"
    )
    (tmp_path / ".gitignore").write_text("__pycache__/\n", encoding="utf-8")
    source = tmp_path / "pricing.py"
    target = tmp_path / "rates.py"
    source.write_text("def price():\n    return 10\n", encoding="utf-8")
    (tests / "test_checkout.py").write_text(
        "from importlib.util import find_spec\n\n"
        "def test_checkout():\n    assert find_spec('pricing') is not None\n",
        encoding="utf-8",
    )
    (tests / "test_rates.py").write_text("def test_rates():\n    assert True\n", encoding="utf-8")

    def git(*args: str) -> None:
        result = run_command(
            [
                "git",
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.com",
                "-c",
                "commit.gpgsign=false",
                "-c",
                "diff.renames=true",
                *args,
            ],
            tmp_path,
        )
        assert result.exit_code == 0, result.combined_output

    git("init")
    git("add", ".")
    git("commit", "-m", "fixture")
    if location == "worktree":
        source.rename(target)
    else:
        if location == "upstream":
            git("branch", "baseline")
            git("branch", "--set-upstream-to=baseline")
        git("mv", source.name, target.name)
        if location == "upstream":
            git("commit", "-m", "move source")

    changed = run_check(tmp_path, mode="changed", use_cache=False)
    full = run_check(tmp_path, mode="full", use_cache=False)
    assert changed.exit_code == full.exit_code == 1
    assert changed.summary["results"][0]["failed"] == full.summary["results"][0]["failed"] == 1
    selection = changed.summary["changed_analysis"]
    assert selection["changed_files"] == ["pricing.py", "rates.py"]
    assert selection["strategy"] == "configuration_change"
    assert selection["fallback_reason"].startswith("Python source moved or removed: pricing.py")


@pytest.mark.parametrize(
    ("target", "named_test"),
    [("'pricing'", True), ("name", True), ("'pricing'", False), ("'rates'", True)],
)
def test_changed_python_import_alias_selects_the_consumer(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, target: str, named_test: bool
) -> None:
    tests = tmp_path / "tests"
    tests.mkdir()
    (tmp_path / "pyproject.toml").write_text(
        "[tool.pytest.ini_options]\npythonpath = ['.']\n", encoding="utf-8"
    )
    (tmp_path / "pricing.py").write_text("def price():\n    return 11\n", encoding="utf-8")
    (tmp_path / "rates.py").write_text("def price():\n    return 10\n", encoding="utf-8")
    (tmp_path / "gateway.py").write_text(
        "from importlib import import_module as resolve\n"
        "name = 'pricing'\n"
        f"def load():\n    return resolve({target})\n",
        encoding="utf-8",
    )
    (tests / "test_checkout.py").write_text(
        "from gateway import load\n\ndef test_checkout():\n    assert load().price() == 10\n",
        encoding="utf-8",
    )
    if named_test:
        (tests / "test_pricing.py").write_text(
            "def test_decoy():\n    assert True\n", encoding="utf-8"
        )
    (tests / "test_other.py").write_text("def test_other():\n    assert True\n", encoding="utf-8")
    monkeypatch.setattr(
        "ai_dev_tools.runners.check.collect_changed_files", lambda _root: ["pricing.py"]
    )

    changed = run_check(tmp_path, mode="changed", use_cache=False)
    selected = changed.summary["changed_analysis"]
    if not named_test:
        assert selected["strategy"] == "broad_fallback"
        assert changed.exit_code == 1
        return
    assert selected["strategy"] == "direct_test_match"
    selects_consumer = target != "'rates'"
    expected = ["test_checkout.py", "test_pricing.py"] if selects_consumer else ["test_pricing.py"]
    assert [Path(path).name for path in selected["selected_tests"]] == expected
    assert changed.exit_code == int(selects_consumer)


@pytest.mark.parametrize("import_from", ["module", "package", "unrelated"])
def test_changed_python_fixture_reexport_through_test_helper(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, import_from: str
) -> None:
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "__init__.py").touch()
    (tmp_path / "pyproject.toml").write_text(
        "[tool.pytest.ini_options]\npythonpath = ['.']\n", encoding="utf-8"
    )
    shared = tmp_path / "shared"
    shared.mkdir()
    fixture_source = "import pytest\n@pytest.fixture\ndef total():\n    return %d\n"
    (shared / "pricing.py").write_text(fixture_source % 11, encoding="utf-8")
    (shared / "shipping.py").write_text(fixture_source % 10, encoding="utf-8")
    helper = {
        "module": "from shared.pricing import total\n",
        "package": "from shared import pricing\ntotal = pricing.total\n",
        "unrelated": "from shared import shipping\ntotal = shipping.total\n",
    }
    (tests / "support.py").write_text(helper[import_from], encoding="utf-8")
    (tests / "test_checkout.py").write_text(
        "from tests.support import total\n\ndef test_checkout(total):\n    assert total == 10\n",
        encoding="utf-8",
    )
    (tests / "test_pricing.py").write_text("def test_decoy():\n    assert True\n", encoding="utf-8")
    monkeypatch.setattr(
        "ai_dev_tools.runners.check.collect_changed_files", lambda _root: ["shared/pricing.py"]
    )

    changed = run_check(tmp_path, mode="changed", use_cache=False)
    full = run_check(tmp_path, mode="full", use_cache=False)
    selected = changed.summary["changed_analysis"]
    assert selected["strategy"] == "direct_test_match"
    affected = import_from != "unrelated"
    expected = ["test_checkout.py", "test_pricing.py"] if affected else ["test_pricing.py"]
    assert [Path(path).name for path in selected["selected_tests"]] == expected
    assert changed.exit_code == full.exit_code == int(affected)


@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize("direct", [False, True])
def test_changed_python_fixture_dependency_through_conftest(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, nested: bool, direct: bool
) -> None:
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "__init__.py").touch()
    (tmp_path / "pyproject.toml").write_text(
        "[tool.pytest.ini_options]\npythonpath = ['.']\n", encoding="utf-8"
    )
    scope = tests / "orders" if nested else tests
    scope.mkdir(exist_ok=True)
    if direct:
        production = "def fee():\n    return 11\n"
        conftest = (
            "import pytest\nfrom pricing import fee\n\n"
            "@pytest.fixture\ndef total():\n    return fee()\n"
        )
    else:
        production = "import pytest\n@pytest.fixture\ndef total():\n    return 11\n"
        (tests / "support.py").write_text("from pricing import total\n", encoding="utf-8")
        conftest = "from tests.support import total\n"
    (tmp_path / "pricing.py").write_text(production, encoding="utf-8")
    (scope / "conftest.py").write_text(conftest, encoding="utf-8")
    (scope / "test_checkout.py").write_text(
        "def test_checkout(total):\n    assert total == 10\n", encoding="utf-8"
    )
    (tests / "test_pricing.py").write_text("def test_decoy():\n    assert True\n", encoding="utf-8")
    if nested:
        catalog = tests / "catalog"
        catalog.mkdir()
        (catalog / "test_unrelated.py").write_text(
            "def test_other():\n    assert True\n", encoding="utf-8"
        )
    monkeypatch.setattr(
        "ai_dev_tools.runners.check.collect_changed_files", lambda _root: ["pricing.py"]
    )

    changed = run_check(tmp_path, mode="changed", use_cache=False)
    full = run_check(tmp_path, mode="full", use_cache=False)
    analysis = changed.summary["changed_analysis"]
    assert analysis["strategy"] == "direct_test_match"
    assert {Path(path) for path in analysis["selected_tests"]} == {
        (scope / "test_checkout.py").relative_to(tmp_path),
        Path("tests/test_pricing.py"),
    }
    assert changed.exit_code == full.exit_code == 1


def test_changed_python_direct_literal_loader_beats_unrelated_filename_match(
    tmp_path: Path,
) -> None:
    tests = tmp_path / "tests"
    tests.mkdir()
    (tmp_path / "pyproject.toml").write_text(
        "[tool.pytest.ini_options]\npythonpath = ['.']\n", encoding="utf-8"
    )
    source = tmp_path / "calc.py"
    source.write_text("def total(): return 10\n", encoding="utf-8")
    (tests / "test_calc.py").write_text("def test_decoy(): assert 1 + 1 == 2\n", encoding="utf-8")
    (tests / "test_contract.py").write_text(
        "from importlib import import_module as load\n"
        "def test_real(): assert load('calc').total() == 10\n",
        encoding="utf-8",
    )
    for command in (
        ["git", "init"],
        ["git", "add", "."],
        [
            "git",
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.com",
            "commit",
            "-m",
            "fixture",
        ],
    ):
        assert run_command(command, tmp_path).exit_code == 0
    source.write_text("def total(): return 11\n", encoding="utf-8")
    full = run_check(tmp_path, mode="full", use_cache=False)
    changed = run_check(tmp_path, mode="changed", use_cache=False)
    assert full.exit_code == changed.exit_code == 1
    assert full.summary["results"][0]["failed"] == changed.summary["results"][0]["failed"] == 1


@pytest.mark.parametrize("layout", ["root-conftest", "suffix-test"])
def test_changed_python_collects_default_pytest_layouts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, layout: str
) -> None:
    tests = tmp_path / "tests"
    tests.mkdir()
    (tmp_path / "pyproject.toml").write_text(
        "[tool.pytest.ini_options]\npythonpath = ['.']\n", encoding="utf-8"
    )
    (tmp_path / "arithmetic.py").write_text("TOTAL = 6\n", encoding="utf-8")
    (tests / "test_arithmetic.py").write_text(
        "def test_decoy():\n    assert True\n", encoding="utf-8"
    )
    if layout == "root-conftest":
        (tmp_path / "conftest.py").write_text(
            "import pytest\nfrom arithmetic import TOTAL\n"
            "@pytest.fixture\ndef total():\n    return TOTAL\n",
            encoding="utf-8",
        )
        name = "test_consumer.py"
        body = "def test_consumer(total):\n    assert total == 14\n"
    else:
        name = "consumer_test.py"
        body = "from arithmetic import TOTAL\ndef test_consumer():\n    assert TOTAL == 14\n"
    (tests / name).write_text(body, encoding="utf-8")
    monkeypatch.setattr(
        "ai_dev_tools.runners.check.collect_changed_files", lambda _root: ["arithmetic.py"]
    )

    result = run_check(tmp_path, mode="changed", use_cache=False)
    assert result.exit_code == 1
    assert result.summary["first_failure"]["test"] == f"tests/{name}::test_consumer"


@pytest.mark.parametrize("config", ["pytest.ini", "pyproject.toml"])
@pytest.mark.parametrize("extra_changed", [[], ["check-output.log"]])
def test_changed_python_custom_pytest_filename_falls_back(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, config: str, extra_changed: list[str]
) -> None:
    pytest_toml = '[tool.pytest.ini_options]\npythonpath = ["."]\n'
    if config == "pytest.ini":
        (tmp_path / config).write_text(
            "[pytest]\npythonpath = .\npython_files = test_*.py spec_*.py\n",
            encoding="utf-8",
        )
    else:
        pytest_toml += 'python_files = ["test_*.py", "spec_*.py"]\n'
    (tmp_path / "pyproject.toml").write_text(pytest_toml, encoding="utf-8")
    (tmp_path / "arithmetic.py").write_text("TOTAL = 6\n", encoding="utf-8")
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_arithmetic.py").write_text(
        "def test_decoy():\n    assert True\n", encoding="utf-8"
    )
    (tests / "spec_consumer.py").write_text(
        "from arithmetic import TOTAL\ndef test_contract():\n    assert TOTAL == 14\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "ai_dev_tools.runners.check.collect_changed_files",
        lambda _root: ["arithmetic.py", *extra_changed],
    )

    result = run_check(tmp_path, mode="changed", use_cache=False)
    assert result.summary["changed_analysis"]["strategy"] == "broad_fallback"
    assert result.exit_code == 1
    assert result.summary["first_failure"]["test"] == "tests/spec_consumer.py::test_contract"


@pytest.mark.parametrize("conftest_dir", [".", "tests"])
@pytest.mark.parametrize("extra_changed", [[], ["check-output.log"]])
def test_changed_python_pytest_plugins_falls_back(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    conftest_dir: str,
    extra_changed: list[str],
) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[tool.pytest.ini_options]\npythonpath = ["."]\n', encoding="utf-8"
    )
    tests = tmp_path / "tests"
    tests.mkdir()
    (tmp_path / "arithmetic.py").write_text("TOTAL = 6\n", encoding="utf-8")
    (tmp_path / "helper_plugin.py").write_text(
        "import pytest\nfrom arithmetic import TOTAL\n"
        "@pytest.fixture\ndef total():\n    return TOTAL\n",
        encoding="utf-8",
    )
    (tmp_path / conftest_dir / "conftest.py").write_text(
        'pytest_plugins = ["helper_plugin"]\n', encoding="utf-8"
    )
    (tests / "test_arithmetic.py").write_text(
        "def test_decoy():\n    assert True\n", encoding="utf-8"
    )
    (tests / "test_consumer.py").write_text(
        "def test_contract(total):\n    assert total == 14\n", encoding="utf-8"
    )
    monkeypatch.setattr(
        "ai_dev_tools.runners.check.collect_changed_files",
        lambda _root: ["arithmetic.py", *extra_changed],
    )
    full = run_check(tmp_path, mode="full", use_cache=False)
    assert full.exit_code == 1
    assert full.summary["first_failure"]["test"] == "tests/test_consumer.py::test_contract"

    changed = run_check(tmp_path, mode="changed", use_cache=False)
    assert changed.exit_code == 1
    assert changed.summary["first_failure"]["test"] == full.summary["first_failure"]["test"]
    assert changed.summary["changed_analysis"]["strategy"] == "broad_fallback"

    # A cached success must not conceal a subsequent change in the plugin dependency.
    source = tmp_path / "arithmetic.py"
    source.write_text("TOTAL = 14\n", encoding="utf-8")
    assert run_check(tmp_path, mode="changed", use_cache=True).exit_code == 0
    source.write_text("TOTAL = 6\n", encoding="utf-8")
    warmed = run_check(tmp_path, mode="changed", use_cache=True)
    assert warmed.exit_code == 1
    assert warmed.summary["first_failure"]["test"] == full.summary["first_failure"]["test"]
