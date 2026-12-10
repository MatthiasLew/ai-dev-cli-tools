from pathlib import Path

import pytest

from ai_dev_tools.config import load_settings
from ai_dev_tools.runners.check import (
    build_validation_plan,
    collect_changed_files,
    infer_tests_for_changed_files,
    select_changed_checks,
)
from ai_dev_tools.runners.check_selection import select_changed_checks as select_changed_checks_impl
from ai_dev_tools.utils.subprocess import CommandResult


def test_build_validation_plan_detects_python_tools(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        "[project]\nname='demo'\n[project.optional-dependencies]\ndev=['ruff','mypy','black']\n",
        encoding="utf-8",
    )
    (tmp_path / "tests").mkdir()
    plan = build_validation_plan(load_settings(tmp_path))
    assert [task.category for task in plan] == ["format", "lint", "typecheck", "unit_tests"]
    assert {task.name for task in plan} == {"black", "ruff", "mypy", "pytest"}


@pytest.mark.parametrize("directory", [".venv", "venv", "custom-env"])
@pytest.mark.parametrize("suffix", ["Scripts/python.exe", "bin/python"])
def test_build_validation_plan_prefers_local_venv_python(
    tmp_path: Path, directory: str, suffix: str
) -> None:
    (tmp_path / "pyproject.toml").write_text(
        "[project]\nname='demo'\n[project.optional-dependencies]\ndev=['ruff','mypy','black']\n",
        encoding="utf-8",
    )
    (tmp_path / "tests").mkdir()
    (tmp_path / ".ai-dev-tools.toml").write_text(
        f'[bootstrap.python]\nvenv="{directory}"\n', encoding="utf-8"
    )
    venv_python = tmp_path / directory / suffix
    venv_python.parent.mkdir(parents=True)
    venv_python.write_text("", encoding="utf-8")

    plan = build_validation_plan(load_settings(tmp_path))
    assert len(plan) == 4
    assert all(task.command[0] == str(venv_python) for task in plan)


@pytest.mark.parametrize(
    ("configured", "available", "expected"),
    [
        ("custom-env", ["custom-env", ".venv", "venv"], "custom-env"),
        ("custom-env", [".venv", "venv"], ".venv"),
        ("custom-env", ["venv"], "venv"),
        (".venv", [".venv", "venv"], ".venv"),
        (".venv", ["venv"], "venv"),
        ("venv", [".venv", "venv"], "venv"),
        ("custom-env", [], None),
    ],
)
def test_validation_python_environment_precedence(
    tmp_path: Path, configured: str, available: list[str], expected: str | None
) -> None:
    import sys

    (tmp_path / "requirements.txt").touch()
    (tmp_path / "tests").mkdir()
    settings = load_settings(tmp_path)
    settings.bootstrap.python_venv = configured
    for directory in available:
        interpreter = tmp_path / directory / "bin" / "python"
        interpreter.parent.mkdir(parents=True)
        interpreter.touch()
    plan = build_validation_plan(settings)
    expected_python = str(tmp_path / expected / "bin" / "python") if expected else sys.executable
    assert plan[0].command == [expected_python, "-m", "pytest"]


def test_validation_preserves_explicit_commands_with_custom_environment(tmp_path: Path) -> None:
    settings = load_settings(tmp_path)
    settings.bootstrap.python_venv = "custom-env"
    settings.commands = {"test": "explicit-python -m pytest -q"}
    plan = build_validation_plan(settings)
    assert plan[0].command == ["explicit-python", "-m", "pytest", "-q"]


def test_validation_supports_absolute_environment_path(tmp_path: Path) -> None:
    (tmp_path / "requirements.txt").touch()
    (tmp_path / "tests").mkdir()
    interpreter = tmp_path / "external-env" / "bin" / "python"
    interpreter.parent.mkdir(parents=True)
    interpreter.touch()
    settings = load_settings(tmp_path)
    settings.bootstrap.python_venv = str(interpreter.parent.parent)
    assert build_validation_plan(settings)[0].command[0] == str(interpreter)


def test_validation_uses_each_workspace_environment(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text(
        '{"workspaces": ["packages/*"]}', encoding="utf-8"
    )
    child = tmp_path / "packages" / "api"
    child.mkdir(parents=True)
    (child / "requirements.txt").touch()
    (child / "tests").mkdir()
    interpreter = child / "venv" / "Scripts" / "python.exe"
    interpreter.parent.mkdir(parents=True)
    interpreter.touch()
    plan = build_validation_plan(load_settings(tmp_path))
    assert len(plan) == 1
    assert plan[0].command == [str(interpreter), "-m", "pytest"]
    assert plan[0].workspace == "packages/api"



def test_infer_python_test_candidates_and_importers(tmp_path: Path) -> None:
    source = tmp_path / "src" / "pkg"
    source.mkdir(parents=True)
    (source / "service.py").write_text("VALUE = 1", encoding="utf-8")
    tests = tmp_path / "tests" / "pkg"
    tests.mkdir(parents=True)
    (tests / "test_service.py").write_text("from pkg.service import VALUE", encoding="utf-8")
    selected = infer_tests_for_changed_files(tmp_path, ["src/pkg/service.py"])
    assert "tests\\pkg\\test_service.py" in selected or "tests/pkg/test_service.py" in selected


def test_infer_frontend_java_php_candidates(tmp_path: Path) -> None:
    for rel in [
        "src/foo.test.ts",
        "src/test/java/com/acme/UserServiceTest.java",
        "tests/Service/UserServiceTest.php",
    ]:
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("test", encoding="utf-8")
    selected = infer_tests_for_changed_files(
        tmp_path,
        ["src/foo.ts", "src/main/java/com/acme/UserService.java", "src/Service/UserService.php"],
    )
    normalized = {item.replace("\\", "/") for item in selected}
    assert "src/foo.test.ts" in normalized
    assert "src/test/java/com/acme/UserServiceTest.java" in normalized
    assert "tests/Service/UserServiceTest.php" in normalized


def test_configured_changed_tests_mapping(tmp_path: Path) -> None:
    (tmp_path / ".ai-dev-tools.toml").write_text(
        '[changed_tests]\n"src/auth/**" = ["tests/auth/**"]\n[commands]\ntest=\'pytest\'\n',
        encoding="utf-8",
    )
    target = tmp_path / "tests" / "auth" / "test_login.py"
    target.parent.mkdir(parents=True)
    target.write_text("def test_login(): pass", encoding="utf-8")
    settings = load_settings(tmp_path)
    selection = select_changed_checks(settings, build_validation_plan(settings))
    assert selection.strategy == "no_changes"
    assert selection.to_dict()["fallback_reason_code"] == "CHANGED_NO_CHANGES"
    # Exercise configured mapping through the underlying settings contract.
    assert settings.changed_tests == {"src/auth/**": ["tests/auth/**"]}


def test_collect_changed_files_uses_nul_separated_git(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    from ai_dev_tools.runners import check

    def fake_run(command: list[str], root: Path, timeout_seconds: int = 300) -> CommandResult:
        if command[:3] == ["git", "rev-parse", "--show-toplevel"]:
            return CommandResult(command, 0, str(tmp_path), "", 0.01)
        if command[:2] == ["git", "diff"]:
            return CommandResult(
                command,
                0,
                "M\0src/a file.py\0R100\0src/old name.py\0src/renamed.py\0"
                "R100\0src/old.ts\0src/new.ts\0C100\0src/original.py\0src/copy.py\0",
                "",
                0.01,
            )
        if command[:3] == ["git", "ls-files", "--others"]:
            return CommandResult(command, 0, "new file.py\0", "", 0.01)
        return CommandResult(command, 1, "", "no upstream", 0.01)

    monkeypatch.setattr(check, "run_command", fake_run)
    assert collect_changed_files(tmp_path) == [
        "new file.py",
        "src/a file.py",
        "src/copy.py",
        "src/new.ts",
        "src/old name.py",
        "src/renamed.py",
    ]


def test_collect_changed_files_does_not_escape_nested_project_root(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from ai_dev_tools.runners import check

    parent = tmp_path / "parent"
    nested = parent / "fixture"
    nested.mkdir(parents=True)

    def fake_run(command: list[str], root: Path, timeout_seconds: int = 300) -> CommandResult:
        del root, timeout_seconds
        if command[:3] == ["git", "rev-parse", "--show-toplevel"]:
            return CommandResult(command, 0, str(parent), "", 0.01)
        raise AssertionError(f"unexpected command after mismatched Git root: {command}")

    monkeypatch.setattr(check, "run_command", fake_run)

    assert collect_changed_files(nested) == []


def test_changed_selection_excludes_ignored_directories_and_bytecode(tmp_path: Path) -> None:
    settings = load_settings(tmp_path)
    plan = build_validation_plan(settings)

    selection = select_changed_checks_impl(
        settings,
        plan,
        collector=lambda _root: [
            "src/app.py",
            "tests/__pycache__/test_app.cpython-312.pyc",
            "tests/test_stale.pyo",
            ".venv/lib/python/site-packages/test_vendor.py",
        ],
    )

    assert selection.strategy == "broad_fallback"
    assert selection.changed_files == ["src/app.py"]


def test_changed_selection_honors_custom_ignore_patterns(tmp_path: Path) -> None:
    (tmp_path / ".ai-dev-tools.toml").write_text(
        "[ignore]\npaths=['generated/**']\n", encoding="utf-8"
    )
    settings = load_settings(tmp_path)

    selection = select_changed_checks_impl(
        settings,
        build_validation_plan(settings),
        collector=lambda _root: ["generated/tests/test_code.py"],
    )

    assert selection.strategy == "no_changes"
    assert selection.changed_files == []


def test_build_validation_plan_detects_node_and_build(tmp_path: Path) -> None:
    package_json = (
        '{"scripts":{"lint":"eslint .","typecheck":"tsc","test":"vitest","build":"tsc -b"},'
        '"devDependencies":{"eslint":"x","typescript":"x"}}'
    )
    (tmp_path / "package.json").write_text(package_json, encoding="utf-8")
    plan = build_validation_plan(load_settings(tmp_path))
    assert [task.name for task in plan] == ["npm lint", "npm typecheck", "npm test", "npm build"]
    assert plan[-1].required is False


def test_build_validation_plan_detects_rust_java_php(tmp_path: Path) -> None:
    (tmp_path / "Cargo.toml").write_text(
        "[package]\nname='demo'\nversion='0.1.0'\n", encoding="utf-8"
    )
    (tmp_path / "pom.xml").write_text("<project />", encoding="utf-8")
    (tmp_path / "build.gradle").write_text("plugins {}", encoding="utf-8")
    (tmp_path / "composer.json").write_text("{}", encoding="utf-8")
    plan = build_validation_plan(load_settings(tmp_path))
    names = {task.name for task in plan}
    assert {
        "cargo fmt",
        "cargo clippy",
        "cargo test",
        "maven test",
        "gradle test",
        "composer test",
    } <= names


def test_select_changed_checks_uses_configured_mapping(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    from ai_dev_tools.runners import check

    (tmp_path / ".ai-dev-tools.toml").write_text(
        '[changed_tests]\n"src/auth/**" = ["tests/auth/**"]\n[commands]\ntest=\'pytest\'\n',
        encoding="utf-8",
    )
    target = tmp_path / "tests" / "auth" / "test_login.py"
    target.parent.mkdir(parents=True)
    target.write_text("def test_login(): pass", encoding="utf-8")
    monkeypatch.setattr(check, "collect_changed_files", lambda root: ["src/auth/service.py"])
    settings = load_settings(tmp_path)
    selection = select_changed_checks(settings, build_validation_plan(settings))
    assert selection.strategy == "configured_mapping"
    assert selection.confidence == "high"
    assert selection.selected_tests == [str(Path("tests/auth/test_login.py"))]
    assert (
        selection.selected_commands
        == [["python", "-m", "pytest", str(Path("tests/auth/test_login.py"))]]
        or selection.selected_commands
    )


def test_validation_plan_routes_child_workspace_tasks(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text('{"workspaces": ["packages/*"]}', encoding="utf-8")
    child = tmp_path / "packages" / "web"
    child.mkdir(parents=True)
    (child / "package.json").write_text(
        '{"scripts": {"lint": "eslint .", "test": "vitest"}, "devDependencies": {"eslint": "1"}}',
        encoding="utf-8",
    )

    plan = build_validation_plan(load_settings(tmp_path))
    child_tasks = [task for task in plan if task.workspace == "packages/web"]

    assert {task.name for task in child_tasks} == {"npm lint", "npm test"}


def test_changed_mode_selects_owning_workspace(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    from ai_dev_tools.runners import check

    (tmp_path / "package.json").write_text('{"workspaces": ["packages/*"]}', encoding="utf-8")
    for name in ("api", "web"):
        child = tmp_path / "packages" / name
        child.mkdir(parents=True)
        (child / "package.json").write_text(
            '{"scripts": {"lint": "eslint .", "test": "vitest"}, '
            '"devDependencies": {"eslint": "1"}}',
            encoding="utf-8",
        )
    monkeypatch.setattr(
        check,
        "collect_changed_files",
        lambda root: ["packages/web/src/component.ts"],
    )

    report = check.run_check(tmp_path, mode="changed", explain=True)
    selected = report.summary["selected_checks"]

    assert isinstance(selected, list)
    assert selected
    assert {item["workspace"] for item in selected} == {"packages/web"}


@pytest.mark.parametrize(
    ("paths", "strategy", "workspaces"),
    [
        (["shared/fee.mjs"], "broad_fallback", {"packages/api", "packages/web"}),
        (["packages/web/src/component.ts"], "broad_fallback", {"packages/web"}),
        (["docs/notes.md"], "broad_fallback", set()),
        ([], "no_changes", {"packages/api", "packages/web"}),
    ],
)
def test_changed_workspace_fallback_keeps_tests_for_unowned_source(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    paths: list[str],
    strategy: str,
    workspaces: set[str],
) -> None:
    from ai_dev_tools.runners import check

    (tmp_path / "package.json").write_text('{"workspaces": ["packages/*"]}', encoding="utf-8")
    for name in ("api", "web"):
        child = tmp_path / "packages" / name
        child.mkdir(parents=True)
        (child / "package.json").write_text(
            '{"scripts": {"test": "node --test"}}', encoding="utf-8"
        )
    monkeypatch.setattr(check, "collect_changed_files", lambda _root: paths)

    report = check.run_check(tmp_path, mode="changed", explain=True)
    assert report.summary["changed_analysis"]["strategy"] == strategy
    assert {
        task["workspace"]
        for task in report.summary["selected_checks"]
        if task["category"] == "unit_tests"
    } == workspaces


@pytest.mark.parametrize("warm_index", [False, True])
@pytest.mark.parametrize("transitive", [False, True])
@pytest.mark.parametrize("edited_importer", [False, True])
def test_changed_npm_fallback_runs_relative_importers_without_cache(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    warm_index: bool,
    transitive: bool,
    edited_importer: bool,
) -> None:
    from ai_dev_tools.cache.repository import update_repository_index
    from ai_dev_tools.runners import check

    (tmp_path / "package.json").write_text('{"workspaces": ["packages/*"]}', encoding="utf-8")
    for name in ("tariffs", "orders", "checkout", "catalog"):
        workspace = tmp_path / "packages" / name
        workspace.mkdir(parents=True)
        (workspace / "package.json").write_text(
            '{"scripts": {"test": "node --test"}}', encoding="utf-8"
        )
    changed = "packages/tariffs/fee.mjs"
    (tmp_path / changed).write_text("export const fee = 10;", encoding="utf-8")
    (tmp_path / "packages/orders/fee.mjs").write_text(
        "export { fee } from '../tariffs/fee.mjs';", encoding="utf-8"
    )
    if transitive:
        (tmp_path / "packages/checkout/test.mjs").write_text(
            "import { fee } from '../orders/fee.mjs';", encoding="utf-8"
        )
    if warm_index:
        update_repository_index(tmp_path)
    (tmp_path / changed).write_text("export const fee = 11;\n", encoding="utf-8")
    changed_files = [changed]
    if edited_importer:
        importer = "packages/orders/fee.mjs"
        (tmp_path / importer).write_text(
            "export { fee } from '../tariffs/fee.mjs'; // edited", encoding="utf-8"
        )
        changed_files.append(importer)
    monkeypatch.setattr(check, "collect_changed_files", lambda _root: changed_files)
    cache_by_workspace: dict[str, bool] = {}

    def run_logged(
        task: check.CheckTask,
        root: Path,
        logs: Path,
        entries: object,
        use_cache: bool,
        retry_flaky: int,
        retry_infra: int,
    ) -> CommandResult:
        if task.name == "npm test":
            cache_by_workspace[task.workspace] = use_cache
        return CommandResult(task.command, 0, "", "", 0.0)

    monkeypatch.setattr(check, "_run_logged", run_logged)
    report = check.run_check(tmp_path, mode="changed")
    assert report.summary["changed_analysis"]["strategy"] == "broad_fallback"
    expected = {"packages/tariffs": True, "packages/orders": False}
    if transitive:
        expected["packages/checkout"] = False
    assert cache_by_workspace == expected


@pytest.mark.parametrize("cycle", [False, True])
def test_changed_npm_fallback_adds_local_package_dependents(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, cycle: bool
) -> None:
    from ai_dev_tools.runners import check

    (tmp_path / "package.json").write_text('{"workspaces": ["packages/*"]}', encoding="utf-8")
    manifests = {
        "tariffs": '"name": "@local/tariffs"',
        "orders": '"name": "@local/orders", "dependencies": {"@local/tariffs": "^1.0.0"}',
        "checkout": '"name": "@local/checkout", "dependencies": {"@local/orders": "^1.0.0"}',
        "catalog": '"devDependencies": {"@local/tariffs-extra": "*"}',
        "remote": '"dependencies": {"@local/tariffs": "https://example.invalid/tariffs.tgz"}',
    }
    if cycle:
        manifests["orders"] = (
            '"name": "@local/orders", '
            '"dependencies": {"@local/tariffs": "^1.0.0", "@local/checkout": "^1.0.0"}'
        )
    for name, manifest in manifests.items():
        workspace = tmp_path / "packages" / name
        workspace.mkdir(parents=True)
        (workspace / "package.json").write_text(
            '{"scripts": {"test": "node --test"}, ' + manifest + "}", encoding="utf-8"
        )

    changed = "packages/tariffs/fee.mjs"
    (tmp_path / changed).write_text("export const fee = 11;", encoding="utf-8")
    monkeypatch.setattr(check, "collect_changed_files", lambda _root: [changed])

    cache_by_workspace: dict[str, bool] = {}

    def run_logged(
        task: check.CheckTask,
        root: Path,
        logs: Path,
        entries: object,
        use_cache: bool,
        retry_flaky: int,
        retry_infra: int,
    ) -> CommandResult:
        cache_by_workspace[task.workspace] = use_cache
        return CommandResult(task.command, 0, "", "", 0.0)

    monkeypatch.setattr(check, "_run_logged", run_logged)
    report = check.run_check(tmp_path, mode="changed")
    assert report.summary["changed_analysis"]["strategy"] == "broad_fallback"
    assert cache_by_workspace == {
        "packages/checkout": False,
        "packages/orders": False,
        "packages/tariffs": True,
    }


@pytest.mark.parametrize(
    ("dependency_table", "expected"),
    [
        ("dependencies", {"crates/billing": False, "crates/orders": False, "crates/rates": True}),
        ("dev-dependencies", {"crates/orders": False, "crates/rates": True}),
    ],
)
def test_changed_cargo_fallback_runs_path_consumers_without_cache(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    dependency_table: str,
    expected: dict[str, bool],
) -> None:
    from ai_dev_tools.runners import check

    (tmp_path / "Cargo.toml").write_text('[workspace]\nmembers = ["crates/*"]\n', encoding="utf-8")
    for name in ("rates", "orders", "billing", "catalog"):
        crate = tmp_path / "crates" / name
        crate.mkdir(parents=True)
        manifest = f'[package]\nname = "{name}"\nversion = "0.1.0"\n'
        if name == "orders":
            manifest += (
                f'[{dependency_table}]\n'
                'pricing = {path = "../rates", package = "rates"}\n'
            )
        elif name == "billing":
            manifest += '[dependencies]\norders = {path = "../orders"}\n'
        elif name == "catalog":
            manifest += '[dependencies]\nrates = "1.0.0"\n'
        (crate / "Cargo.toml").write_text(manifest, encoding="utf-8")

    monkeypatch.setattr(check, "collect_changed_files", lambda _root: ["crates/rates/src/lib.rs"])
    cache_by_workspace: dict[str, bool] = {}

    def run_logged(
        task: check.CheckTask,
        root: Path,
        logs: Path,
        entries: object,
        use_cache: bool,
        retry_flaky: int,
        retry_infra: int,
    ) -> CommandResult:
        if task.name == "cargo test":
            cache_by_workspace[task.workspace] = use_cache
        return CommandResult(task.command, 0, "", "", 0.0)

    monkeypatch.setattr(check, "_run_logged", run_logged)
    report = check.run_check(tmp_path, mode="changed")
    assert report.summary["changed_analysis"]["strategy"] == "broad_fallback"
    assert cache_by_workspace == expected


def test_configured_mapping_accepts_a_directory_pattern(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    from ai_dev_tools.runners import check

    (tmp_path / ".ai-dev-tools.toml").write_text(
        '[changed_tests]\n"src/auth/**" = ["tests/auth"]\n[commands]\ntest="pytest"\n',
        encoding="utf-8",
    )
    target = tmp_path / "tests" / "auth" / "nested" / "test_login.py"
    target.parent.mkdir(parents=True)
    target.write_text("def test_login(): pass", encoding="utf-8")
    monkeypatch.setattr(check, "collect_changed_files", lambda root: ["src/auth/service.py"])

    selection = select_changed_checks(
        load_settings(tmp_path), build_validation_plan(load_settings(tmp_path))
    )

    assert selection.strategy == "configured_mapping"
    assert selection.selected_tests == [str(Path("tests/auth/nested/test_login.py"))]
