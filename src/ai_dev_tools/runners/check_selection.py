from __future__ import annotations

import ast
import fnmatch
import os
import re
import sys
from collections.abc import Callable, Iterator
from dataclasses import replace
from itertools import islice
from pathlib import Path

from ai_dev_tools.cache.graph import related_tests as graph_related_tests
from ai_dev_tools.cache.graph import shortest_reason_paths
from ai_dev_tools.cache.repository import (
    is_ignored_path,
    read_repository_index,
    update_repository_index,
)
from ai_dev_tools.config import Settings
from ai_dev_tools.runners.check_models import ChangedSelection, ChangedStrategy, CheckTask
from ai_dev_tools.utils.subprocess import CommandResult, run_command

_PYTHON_STATIC_IMPORT = re.compile(
    r"^(?:from\s+([A-Za-z_][\w.]*)\s+import|import\s+([A-Za-z_][\w.]*))",
    re.MULTILINE,
)
_FOCUSED_TEST_SUFFIXES = {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".java", ".php"}
CHANGED_SOURCE_SUFFIXES = _FOCUSED_TEST_SUFFIXES | {".rs"}
_MAX_TEST_PROBES = 64
_MAX_LOADER_PROBES = 32
_MAX_LOADER_BYTES = 64 * 1024


def select_changed_checks(
    settings: Settings,
    plan: list[CheckTask],
    collector: Callable[[Path], list[str]] | None = None,
) -> ChangedSelection:
    changed_files = [
        path
        for path in (collector or collect_changed_files)(settings.project_root)
        if not _is_ignored_changed_path(path, settings.ignore_paths)
    ]
    if not changed_files:
        return ChangedSelection("no_changes", "high", [], [], [], "No changed files detected.")
    config_reason = _configuration_change_reason(changed_files)
    if config_reason:
        return ChangedSelection(
            "configuration_change",
            "low",
            changed_files,
            [],
            [],
            config_reason,
        )
    direct_changed_tests = [path for path in changed_files if _is_test_path(Path(path))]
    if direct_changed_tests and len(direct_changed_tests) != len(changed_files):
        return ChangedSelection(
            "mixed_changes",
            "low",
            changed_files,
            [],
            [],
            "Test and non-test files changed together. Running the full unit-test plan.",
        )
    if direct_changed_tests:
        return ChangedSelection(
            "changed_test_direct",
            "high",
            changed_files,
            sorted(direct_changed_tests),
            _commands_for_selected_tests(plan, sorted(direct_changed_tests)),
            None,
        )
    configured_tests = _configured_changed_tests(settings, changed_files)
    if configured_tests:
        return ChangedSelection(
            "configured_mapping",
            "high",
            changed_files,
            configured_tests,
            _commands_for_selected_tests(plan, configured_tests),
            None,
        )
    selected_tests = infer_tests_for_changed_files(settings.project_root, changed_files)
    if selected_tests:
        for rel in changed_files:
            if Path(rel).suffix.lower() == ".py" and not (settings.project_root / rel).is_file():
                return ChangedSelection(
                    "configuration_change",
                    "low",
                    changed_files,
                    [],
                    [],
                    f"Python source moved or removed: {rel}. Running the full unit-test plan.",
                )
        single_python_plan = (
            all(Path(path).suffix == ".py" for path in selected_tests)
            and not any(task.workspace for task in plan if task.category == "unit_tests")
        )
        if (
            single_python_plan
            and any(Path(path).suffix == ".py" for path in changed_files)
            and _has_pytest_filename_override(settings.project_root)
        ):
            return ChangedSelection(
                "broad_fallback",
                "low",
                changed_files,
                [],
                [],
                "Custom pytest file patterns; running the full unit-test plan.",
            )
        if (
            single_python_plan
            and any(Path(path).suffix.lower() == ".py" for path in changed_files)
            and _has_local_pytest_plugins(settings.project_root)
        ):
            return ChangedSelection(
                "broad_fallback",
                "low",
                changed_files,
                [],
                [],
                "Local pytest plugin declarations; running the full unit-test plan.",
            )
        if single_python_plan and all(Path(path).suffix == ".py" for path in changed_files):
            selected_tests = _include_python_indirect_tests(
                settings.project_root, changed_files, selected_tests
            )
        strategy: ChangedStrategy = "direct_test_match"
        return ChangedSelection(
            strategy,
            "medium",
            changed_files,
            selected_tests,
            _commands_for_selected_tests(plan, selected_tests),
            None,
        )
    return ChangedSelection(
        "broad_fallback",
        "low",
        changed_files,
        [],
        [],
        "Changed files were detected, but no reliable test dependency map is available yet.",
    )


def add_reason_paths(root: Path, selection: ChangedSelection) -> ChangedSelection:
    index = update_repository_index(root)
    paths = shortest_reason_paths(
        index.get("graph"),
        selection.changed_files,
        selected_files=selection.selected_tests,
        selected_tests=selection.selected_tests,
        selected_commands=selection.selected_commands,
        selection_reason_code=f"CHANGED_{selection.strategy.upper()}",
    )
    return replace(selection, reason_paths=paths)


def collect_changed_files(
    root: Path,
    command_runner: Callable[[list[str], Path, int], CommandResult] = run_command,
) -> list[str]:
    top_level = command_runner(["git", "rev-parse", "--show-toplevel"], root, 30)
    if top_level.exit_code != 0 or not top_level.stdout.strip():
        return []
    try:
        if Path(top_level.stdout.strip()).resolve() != root.resolve():
            return []
    except OSError:
        return []
    seen: dict[str, None] = {}
    commands = [
        ["git", "diff", "--name-status", "-z"],
        ["git", "diff", "--cached", "--name-status", "-z"],
        ["git", "ls-files", "--others", "--exclude-standard", "-z"],
    ]
    upstream = command_runner(
        ["git", "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"], root, 30
    )
    if upstream.exit_code == 0 and upstream.stdout.strip():
        commands.append(["git", "diff", "--name-status", "-z", upstream.stdout.strip() + "...HEAD"])
    for command in commands:
        result = command_runner(command, root, 30)
        if result.exit_code != 0:
            continue
        paths = _diff_paths(result.stdout) if command[1] == "diff" else _split_nul(result.stdout)
        for item in paths:
            if item:
                seen[item] = None
    return sorted(seen)


def infer_tests_for_changed_files(root: Path, changed_files: list[str]) -> list[str]:
    selected: dict[str, None] = {}
    index = read_repository_index(root)
    for rel in graph_related_tests(index.get("graph"), changed_files):
        _add_existing(root, selected, rel)
    for rel in changed_files:
        path = Path(rel)
        if _is_test_path(path):
            _add_existing(root, selected, rel)
            continue
        candidates = _candidate_tests_for_source(path)
        for candidate in candidates:
            _add_existing(root, selected, candidate)
        for importer in _python_importing_tests(root, path):
            selected[importer] = None
    return sorted(selected)


def _configuration_change_reason(changed_files: list[str]) -> str | None:
    broad_files = {
        "pyproject.toml",
        "pytest.ini",
        "tox.ini",
        "noxfile.py",
        "package.json",
        "pnpm-workspace.yaml",
        "jest.config.js",
        "jest.config.ts",
        "vitest.config.js",
        "vitest.config.ts",
        "pom.xml",
        "build.gradle",
        "build.gradle.kts",
        "settings.gradle",
        "settings.gradle.kts",
        "Cargo.toml",
        "Cargo.lock",
        "composer.json",
        "phpunit.xml",
    }
    for rel in changed_files:
        path = Path(rel)
        normalized = path.as_posix()
        if path.name == "conftest.py" or "fixtures" in path.parts:
            return f"Shared test fixture changed: {rel}"
        if (
            path.suffix == ".py"
            and "tests" in path.parts[:-1]
            and not path.name.startswith("test_")
            and not path.stem.endswith("_test")
        ):
            return f"Python test support file changed: {rel}"
        if normalized in broad_files or path.name in broad_files:
            return f"Project or test configuration changed: {rel}"
    return None


def _has_pytest_filename_override(root: Path) -> bool:
    # Let pytest apply its own precedence and pattern rules instead of guessing.
    setting = re.compile(rb"""(?m)^[ \t]*(?:python_files|"python_files"|'python_files')[ \t]*=""")
    return any(
        setting.search(_read_python_probe(root, root / name))
        for name in (
            "pytest.ini",
            ".pytest.ini",
            "pyproject.toml",
            "tox.ini",
            "setup.cfg",
            "pytest.toml",
            ".pytest.toml",
        )
    )


def _has_local_pytest_plugins(root: Path) -> bool:
    # Plugin-provided fixtures and hooks may affect tests without a direct import.
    # Do not import plugins during planning, or assume we know their dependencies.
    declaration = re.compile(rb"(?m)^[ \t]*pytest_plugins[ \t]*(?::[^=\n]+)?=")
    return any(
        declaration.search(_read_python_probe(root, root / name))
        for name in ("conftest.py", "tests/conftest.py")
    )


def _candidate_tests_for_source(path: Path) -> list[str]:
    stem = path.stem
    suffix = path.suffix.lower()
    parts = list(path.parts)
    candidates: list[str] = []
    if suffix == ".py":
        relative_parts = parts[1:] if parts and parts[0] in {"src", "lib"} else parts
        if relative_parts:
            relative_parts[-1] = f"test_{stem}.py"
            candidates.append(str(Path("tests", *relative_parts)))
        candidates.append(str(Path("tests", f"test_{stem}.py")))
    if suffix in {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}:
        candidates.extend(
            [
                str(path.with_name(f"{stem}.test{suffix}")),
                str(path.with_name(f"{stem}.spec{suffix}")),
                str(Path("tests", f"{stem}.test{suffix}")),
                str(Path("tests", f"{stem}.spec{suffix}")),
            ]
        )
    if suffix == ".java" and parts[:3] == ["src", "main", "java"]:
        test_parts = ["src", "test", "java", *parts[3:]]
        test_parts[-1] = f"{stem}Test.java"
        candidates.append(str(Path(*test_parts)))
    if suffix == ".php":
        rel_parts = parts[1:] if parts and parts[0] == "src" else parts
        if rel_parts:
            rel_parts[-1] = f"{stem}Test.php"
            candidates.append(str(Path("tests", *rel_parts)))
    return candidates


def _python_importing_tests(root: Path, source_path: Path) -> list[str]:
    if source_path.suffix.lower() != ".py" or not (root / "tests").exists():
        return []
    module = ".".join(source_path.with_suffix("").parts)
    if module.startswith("src."):
        module = module[4:]
    needle_options = {
        f"import {module}",
        f"from {module} import",
        f"from {module.rsplit('.', 1)[0]} import" if "." in module else "",
    }
    matches: list[str] = []
    for test_path in _ordered_python_tests(root):
        resolved = _checkout_path(root, test_path)
        if resolved is None:
            continue
        text = resolved.read_text(encoding="utf-8", errors="replace")
        if any(needle and needle in text for needle in needle_options):
            matches.append(str(test_path.relative_to(root)))
    return matches


def _include_python_indirect_tests(
    root: Path, changed_files: list[str], initial_tests: list[str]
) -> list[str]:
    modules = {
        ".".join(Path(path).with_suffix("").parts).removeprefix("src.") for path in changed_files
    }
    selected = set(initial_tests)
    dependencies: dict[Path, set[str | None]] = {}
    tests = list(islice(_ordered_python_tests(root), _MAX_TEST_PROBES))
    for test in tests:
        relative = str(test.relative_to(root))
        if relative in selected:
            continue
        text = _read_python_probe(root, test)
        if text and (
            (b"import_module" in text and bool(modules & _python_dependency_targets(root, test)))
            or _test_imports_python_dependency(
                root, text.decode("utf-8", errors="replace"), modules, dependencies
            )
        ):
            selected.add(relative)

    # Leave the existing import pass first so conftest probes cannot displace its choices.
    scopes: dict[Path, bool] = {}
    for test in tests:
        relative = str(test.relative_to(root))
        if (
            relative not in selected
            and _checkout_path(root, test) is not None
            and _affected_conftest(root, test, modules, dependencies, scopes)
        ):
            selected.add(relative)
    return sorted(selected)


def _affected_conftest(
    root: Path,
    test: Path,
    targets: set[str],
    dependencies: dict[Path, set[str | None]],
    scopes: dict[Path, bool],
) -> bool:
    tests = root / "tests"
    for directory in reversed(test.parents):
        if directory != root and not directory.is_relative_to(tests):
            continue
        if directory not in scopes and len(scopes) < _MAX_LOADER_PROBES:
            text = _read_python_probe(root, directory / "conftest.py")
            scopes[directory] = bool(text) and _test_imports_python_dependency(
                root,
                text.decode("utf-8", errors="replace"),
                targets,
                dependencies,
                test_helpers_only=True,
            )
        if scopes.get(directory):
            return True
    return False


def _is_default_pytest_filename(name: str) -> bool:
    return name.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py"))


def _ordered_python_tests(root: Path) -> Iterator[Path]:
    for directory, directories, files in os.walk(root / "tests"):
        folder = Path(directory)
        if _checkout_path(root, folder) is None:
            directories.clear()
            continue
        directories.sort()
        for name in sorted(item for item in files if _is_default_pytest_filename(item)):
            yield folder / name


def _test_imports_python_dependency(
    root: Path,
    test_text: str,
    targets: set[str],
    dependencies: dict[Path, set[str | None]],
    *,
    test_helpers_only: bool = False,
) -> bool:
    for match in _PYTHON_STATIC_IMPORT.finditer(test_text, 0, _MAX_LOADER_BYTES):
        module = match[1] or match[2]
        parts = module.split(".")
        if not all(part.isidentifier() for part in parts):
            continue
        # Conftest can define fixtures using a changed module directly.
        if test_helpers_only and module in targets:
            return True
        relative = Path(*parts).with_suffix(".py")
        for path in (root / relative, root / "src" / relative):
            if test_helpers_only and not path.is_relative_to(root / "tests"):
                continue
            if path not in dependencies:
                if len(dependencies) >= _MAX_LOADER_PROBES:
                    continue
                dependencies[path] = _python_dependency_targets(root, path)
            matches = dependencies[path]
            # A variable can name any changed module. Include this loader's direct consumer.
            if targets & matches or (not test_helpers_only and None in matches):
                return True
    return False


def _checkout_path(root: Path, path: Path) -> Path | None:
    try:
        resolved = path.resolve(strict=True)
        if resolved.is_relative_to(root.resolve()):
            return resolved
    except (OSError, RuntimeError):
        pass
    return None


def _read_python_probe(root: Path, path: Path) -> bytes:
    resolved = _checkout_path(root, path)
    try:
        if resolved is not None and resolved.is_file():
            with resolved.open("rb") as source:
                text = source.read(_MAX_LOADER_BYTES + 1)
            if len(text) <= _MAX_LOADER_BYTES:
                return text
    except (OSError, RuntimeError):
        pass
    return b""


def _python_dependency_targets(root: Path, path: Path) -> set[str | None]:
    text = _read_python_probe(root, path)
    is_test_helper = path.is_relative_to(root / "tests")
    if not text or (not is_test_helper and b"import_module" not in text):
        return set()
    try:
        tree = ast.parse(text)
    except (RuntimeError, SyntaxError, ValueError):
        return set()

    aliases = {
        item.asname
        for node in tree.body
        if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module == "importlib"
        for item in node.names
        if item.name == "import_module" and item.asname is not None
    }
    targets: set[str | None] = set()
    if is_test_helper:
        # Test helpers can re-export fixtures from local Python modules.
        for statement in tree.body:
            if isinstance(statement, ast.ImportFrom) and statement.level == 0 and statement.module:
                targets.add(statement.module)
                targets.update(f"{statement.module}.{item.name}" for item in statement.names)
    if not aliases:
        return targets
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in aliases
            and node.args
        ):
            argument = node.args[0]
            if isinstance(argument, ast.Name):
                targets.add(None)
            elif isinstance(argument, ast.Constant) and isinstance(argument.value, str):
                targets.add(argument.value)
    return targets


def _configured_changed_tests(settings: Settings, changed_files: list[str]) -> list[str]:
    selected: dict[str, None] = {}
    for source_pattern, test_patterns in settings.changed_tests.items():
        if not any(
            fnmatch.fnmatch(path.replace("\\", "/"), source_pattern) for path in changed_files
        ):
            continue
        for pattern in test_patterns:
            for match in _matching_test_files(settings.project_root, pattern):
                selected[str(match.relative_to(settings.project_root))] = None
    return sorted(selected)


def _matching_test_files(root: Path, pattern: str) -> list[Path]:
    files: dict[Path, None] = {}
    for match in root.glob(pattern):
        if match.is_file():
            files[match] = None
        elif match.is_dir():
            for child in match.rglob("*"):
                if child.is_file():
                    files[child] = None
    return sorted(files)


def _commands_for_selected_tests(
    plan: list[CheckTask], selected_tests: list[str]
) -> list[list[str]]:
    commands: list[list[str]] = []
    if not selected_tests:
        return commands
    if any(Path(path).suffix.lower() not in _FOCUSED_TEST_SUFFIXES for path in selected_tests):
        return [task.command for task in plan if task.category == "unit_tests"]
    if any(path.endswith(".py") for path in selected_tests):
        pytest_cmd = next((task.command for task in plan if task.name == "pytest"), None)
        python_bin = pytest_cmd[0] if pytest_cmd else sys.executable
        commands.append(
            [python_bin, "-m", "pytest", *(path for path in selected_tests if path.endswith(".py"))]
        )
    if any(
        path.endswith((".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs")) for path in selected_tests
    ):
        npm_test = next((task.command for task in plan if task.name == "npm test"), ["npm", "test"])
        commands.append(npm_test)
    if any(path.endswith(".java") for path in selected_tests):
        maven = next((task.command for task in plan if task.name == "maven test"), None)
        gradle = next((task.command for task in plan if task.name == "gradle test"), None)
        commands.append(maven or gradle or ["mvn", "test"])
    if any(path.endswith(".php") for path in selected_tests):
        commands.append(
            next(
                (task.command for task in plan if task.name == "composer test"),
                ["composer", "test"],
            )
        )
    return commands


def _is_test_path(path: Path) -> bool:
    text = path.as_posix().lower()
    return (
        "/tests/" in f"/{text}"
        or ".test." in text
        or ".spec." in text
        or path.name.startswith("test_")
    )


def _is_ignored_changed_path(relative: str, ignored: set[str]) -> bool:
    """Apply repository ignore rules before selecting focused validation targets."""
    normalized = relative.replace("\\", "/").strip("/")
    return Path(normalized).suffix.lower() in {".pyc", ".pyo"} or is_ignored_path(
        normalized, ignored
    )


def _add_existing(root: Path, selected: dict[str, None], rel: str) -> None:
    path = root / rel
    if path.exists() and path.is_file():
        selected[str(path.relative_to(root))] = None


def _diff_paths(output: str) -> list[str]:
    entries = iter(_split_nul(output))
    paths: list[str] = []
    for status in entries:
        source = next(entries, "")
        if status.startswith(("R", "C")):
            # Keep the old import path for a moved Python source.
            if (
                status.startswith("R")
                and Path(source).suffix.lower() == ".py"
                and not _is_test_path(Path(source))
            ):
                paths.append(source)
            paths.append(next(entries, ""))
        else:
            paths.append(source)
    return paths


def _split_nul(output: str) -> list[str]:
    return [item for item in output.split("\0") if item]
