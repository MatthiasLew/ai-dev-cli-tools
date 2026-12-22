from __future__ import annotations

import glob
import json
import os
import re
import tomllib
from pathlib import Path

from ai_dev_tools.detectors.runtime import detect_runtime_requirements
from ai_dev_tools.models.workspace import Workspace

_IGNORED = {
    ".git",
    ".ai",
    ".venv",
    "env",
    "venv",
    "node_modules",
    "dist",
    "build",
    "target",
    "vendor",
}


def detect_workspaces(root: Path) -> list[Workspace]:
    candidates: dict[Path, set[str]] = {root.resolve(): set()}
    _add_manifest_roots(root, candidates)
    _add_declared_workspaces(root, candidates)
    workspaces = [_workspace(root, path, sources) for path, sources in candidates.items()]
    result = [workspace for workspace in workspaces if workspace is not None]
    return sorted(result, key=lambda item: (item.root.count("/"), item.root, item.workspace_id))


def owning_workspace(workspaces: list[Workspace], relative_path: str) -> Workspace | None:
    owners = [workspace for workspace in workspaces if workspace.owns(relative_path)]
    return max(owners, key=lambda item: len(item.root), default=None)


def _add_manifest_roots(root: Path, candidates: dict[Path, set[str]]) -> None:
    manifests = {
        "pyproject.toml",
        "package.json",
        "Cargo.toml",
        "pom.xml",
        "build.gradle",
        "build.gradle.kts",
        "composer.json",
    }
    for current, directories, files in os.walk(root):
        current_path = Path(current)
        directories[:] = sorted(
            name
            for name in directories
            if name.lower() not in _IGNORED
            and not (current_path.name in {"test", "tests"} and name == "fixtures")
        )
        for name in sorted(manifests & set(files)):
            path = current_path / name
            resolved = path.parent.resolve()
            candidates.setdefault(resolved, set()).add(_rel(root, path))


def npm_workspace_dependents(root: Path, changed_workspaces: set[str]) -> set[str]:
    """Find transitive dependents of uniquely named, explicitly declared npm workspaces."""
    npm_roots = _npm_workspace_roots(root)
    manifests: dict[str, dict[str, object]] = {}
    names: dict[str, list[str]] = {}
    resolved_root = root.resolve()
    for workspace in npm_roots:
        manifest_path = workspace / "package.json"
        try:
            if not manifest_path.resolve().is_relative_to(resolved_root):
                continue
        except (OSError, RuntimeError):
            continue
        manifest = _json(manifest_path)
        relative = _rel(root, workspace)
        manifests[relative] = manifest
        name = manifest.get("name")
        if isinstance(name, str) and name:
            names.setdefault(name, []).append(relative)

    local_paths = {name: roots[0] for name, roots in names.items() if len(roots) == 1}
    reverse_dependencies: dict[str, set[str]] = {}
    for relative, manifest in manifests.items():
        for field in (
            "dependencies",
            "devDependencies",
            "optionalDependencies",
            "peerDependencies",
        ):
            dependencies = manifest.get(field)
            if not isinstance(dependencies, dict):
                continue
            for name, spec in dependencies.items():
                if (
                    name in local_paths
                    and isinstance(spec, str)
                    and spec
                    and ":" not in spec
                    and "/" not in spec
                    and chr(92) not in spec
                ):
                    reverse_dependencies.setdefault(local_paths[name], set()).add(relative)

    pending = list(changed_workspaces)
    visited = set(changed_workspaces)
    dependents: set[str] = set()
    while pending:
        consumers = reverse_dependencies.get(pending.pop(), set())
        dependents.update(consumers)
        pending.extend(consumers - visited)
        visited.update(consumers)
    return dependents


def _cargo_workspace_dependencies(
    root: Path, crate_root: Path, tables: dict[str, object]
) -> tuple[Path, dict[str, object]]:
    package = tables.get("package")
    explicit = package.get("workspace") if isinstance(package, dict) else None
    if isinstance(explicit, str):
        ancestors = [Path(os.path.normpath(crate_root / explicit))]
    else:
        ancestors = [crate_root, *crate_root.parents]
    for directory in ancestors:
        manifest = directory / "Cargo.toml"
        if _ignored(root, manifest):
            continue
        workspace = _toml(manifest).get("workspace")
        if isinstance(workspace, dict):
            dependencies = workspace.get("dependencies")
            return directory, dependencies if isinstance(dependencies, dict) else {}
    return crate_root, {}


def cargo_path_dependents(
    root: Path, changed_workspaces: set[str], candidates: set[str]
) -> set[str]:
    """Find consumers of affected local libraries, including inherited and dev paths."""
    root = root.resolve()
    changed = {root / workspace for workspace in changed_workspaces}
    consumers: dict[Path, set[str]] = {}
    dev_consumers: dict[Path, set[str]] = {}
    selected: set[str] = set()
    for workspace in candidates:
        crate_root = root / workspace
        manifest = crate_root / "Cargo.toml"
        if _ignored(root, manifest):
            continue
        tables = _toml(manifest)
        workspace_root, inherited = _cargo_workspace_dependencies(root, crate_root, tables)
        # Build dependencies may change generated library code. Include all
        # target-specific tables conservatively: the eventual Cargo invocation
        # may select a different target from the host doing the planning.
        dependency_tables = [tables]
        targets = tables.get("target")
        if isinstance(targets, dict):
            dependency_tables.extend(
                target for target in targets.values() if isinstance(target, dict)
            )
        for table in dependency_tables:
            for section in ("dependencies", "build-dependencies", "dev-dependencies"):
                dependencies = table.get(section)
                if not isinstance(dependencies, dict):
                    continue
                for name, spec in dependencies.items():
                    base = crate_root
                    if isinstance(spec, dict) and spec.get("workspace") is True:
                        spec = inherited.get(name)
                        base = workspace_root
                    path = spec.get("path") if isinstance(spec, dict) else None
                    if not isinstance(path, str) or not path:
                        continue
                    dependency = Path(os.path.normpath(base / path))
                    edges = dev_consumers if section == "dev-dependencies" else consumers
                    edges.setdefault(dependency, set()).add(workspace)

    visited = changed.copy()
    pending = list(changed)
    while pending:
        for workspace in consumers.get(pending.pop(), ()):
            selected.add(workspace)
            consumer = root / workspace
            if consumer not in visited:
                visited.add(consumer)
                pending.append(consumer)
    # A dev-only edge affects the consumer's tests, not its library or
    # downstream consumers. Apply it after resolving the library closure.
    for dependency in visited:
        selected.update(dev_consumers.get(dependency, ()))
    return selected


def _npm_workspace_roots(root: Path) -> dict[Path, set[str]]:
    candidates: dict[Path, set[str]] = {}
    package = _json(root / "package.json")
    raw_workspaces = package.get("workspaces", [])
    if isinstance(raw_workspaces, dict):
        raw_workspaces = raw_workspaces.get("packages", [])
    if isinstance(raw_workspaces, list):
        for pattern in raw_workspaces:
            if isinstance(pattern, str):
                _add_glob(root, pattern, "package.json#workspaces", candidates)

    return candidates


def _add_declared_workspaces(root: Path, candidates: dict[Path, set[str]]) -> None:
    for path, sources in _npm_workspace_roots(root).items():
        candidates.setdefault(path, set()).update(sources)

    pnpm = _text(root / "pnpm-workspace.yaml")
    for pattern in re.findall(r"^\s*-\s*['\"]?([^'\"#]+)", pnpm, re.MULTILINE):
        _add_glob(root, pattern.strip(), "pnpm-workspace.yaml", candidates)

    cargo = _toml(root / "Cargo.toml")
    cargo_workspace = cargo.get("workspace", {})
    if isinstance(cargo_workspace, dict) and isinstance(cargo_workspace.get("members"), list):
        for pattern in cargo_workspace["members"]:
            if isinstance(pattern, str):
                _add_glob(root, pattern, "Cargo.toml#workspace", candidates)

    pom = _text(root / "pom.xml")
    for module in re.findall(r"<module>\s*([^<]+)\s*</module>", pom):
        _add_root(root, module.strip(), "pom.xml#modules", candidates)

    gradle = _text(root / "settings.gradle") + "\n" + _text(root / "settings.gradle.kts")
    for declaration in re.findall(r"\binclude\s*\(?\s*([^\n\r\)]+)", gradle):
        for module in re.findall(r"['\"]:([^'\"]+)['\"]", declaration):
            _add_root(root, module.replace(":", "/"), "Gradle settings", candidates)


def _add_glob(root: Path, pattern: str, source: str, candidates: dict[Path, set[str]]) -> None:
    normalized = pattern.replace("\\", "/").rstrip("/")
    for value in glob.glob(str(root / normalized)):
        path = Path(value)
        if path.is_dir() and not _ignored(root, path):
            candidates.setdefault(path.resolve(), set()).add(source)


def _add_root(root: Path, relative: str, source: str, candidates: dict[Path, set[str]]) -> None:
    path = (root / relative).resolve()
    try:
        path.relative_to(root.resolve())
    except ValueError:
        return
    if path.is_dir() and not _ignored(root, path):
        candidates.setdefault(path, set()).add(source)


def _workspace(root: Path, path: Path, sources: set[str]) -> Workspace | None:
    configs = [
        name
        for name in (
            "pyproject.toml",
            "requirements.txt",
            "package.json",
            "pnpm-lock.yaml",
            "yarn.lock",
            "package-lock.json",
            "Cargo.toml",
            "pom.xml",
            "build.gradle",
            "build.gradle.kts",
            "composer.json",
        )
        if (path / name).exists()
    ]
    if not configs and path != root.resolve():
        return None
    technologies: list[str] = []
    if any(name in configs for name in ("pyproject.toml", "requirements.txt")):
        technologies.append("python")
    if "package.json" in configs:
        technologies.append("node")
    if "Cargo.toml" in configs:
        technologies.append("rust")
    if any(name in configs for name in ("pom.xml", "build.gradle", "build.gradle.kts")):
        technologies.append("java")
    if "composer.json" in configs:
        technologies.append("php")
    kind = "mixed" if len(technologies) > 1 else technologies[0] if technologies else "root"
    relative = _rel(root, path)
    package_manager = _package_manager(configs, path)
    commands = _commands(path, technologies, package_manager)
    config_files = tuple(sorted({*configs, *sources}))
    workspace_id = relative.replace("/", ":") if relative else "root"
    return Workspace(
        workspace_id=workspace_id,
        root=relative,
        kind=kind,
        technologies=tuple(technologies),
        package_manager=package_manager,
        config_files=config_files,
        commands=commands,
        runtime_requirements=tuple(detect_runtime_requirements(path)),
    )


def _commands(path: Path, technologies: list[str], package_manager: str | None) -> dict[str, str]:
    commands: dict[str, str] = {}
    if "python" in technologies:
        commands["test"] = "python -m pytest"
    if "node" in technologies and package_manager:
        package = _json(path / "package.json")
        scripts = package.get("scripts", {})
        if isinstance(scripts, dict):
            for name in ("test", "lint", "typecheck", "build"):
                if isinstance(scripts.get(name), str):
                    commands[name] = f"{package_manager} run {name}"
    if package_manager == "cargo":
        commands["test"] = "cargo test"
    if package_manager == "maven":
        commands["test"] = "mvn test"
    if package_manager == "gradle":
        commands["test"] = "gradle test"
    if package_manager == "composer":
        commands.setdefault("install", "composer install --no-interaction")
    return commands


def _package_manager(configs: list[str], path: Path) -> str | None:
    if "pnpm-lock.yaml" in configs:
        return "pnpm"
    if "yarn.lock" in configs:
        return "yarn"
    if "package-lock.json" in configs or "package.json" in configs:
        return "npm"
    if "Cargo.toml" in configs:
        return "cargo"
    if "pom.xml" in configs:
        return "maven"
    if "build.gradle" in configs or "build.gradle.kts" in configs:
        return "gradle"
    if "composer.json" in configs:
        return "composer"
    if "pyproject.toml" in configs or "requirements.txt" in configs:
        return "python"
    return None


def _ignored(root: Path, path: Path) -> bool:
    try:
        relative = path.resolve().relative_to(root.resolve())
    except ValueError:
        return True
    return any(part.lower() in _IGNORED for part in relative.parts)


def _rel(root: Path, path: Path) -> str:
    value = path.resolve().relative_to(root.resolve()).as_posix()
    return "" if value == "." else value


def _text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _json(path: Path) -> dict[str, object]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _toml(path: Path) -> dict[str, object]:
    try:
        with path.open("rb") as handle:
            value = tomllib.load(handle)
            return value if isinstance(value, dict) else {}
    except (OSError, tomllib.TOMLDecodeError):
        return {}
