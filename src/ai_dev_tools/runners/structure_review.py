"""Conservative, read-only placement hints from Git index paths (not file contents)."""

from __future__ import annotations

import subprocess
from collections.abc import Sequence
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import TypedDict

MAX_PATHS = 20
MAX_TRACKED = 20_000
MAX_INDEX_BYTES = 2_000_000
MANIFESTS = {"pyproject.toml", "package.json", "Cargo.toml", "go.mod", "pom.xml"}
PACKAGE_CONTAINERS = {"packages", "apps", "services", "crates"}
DOC_SUFFIXES = {".md", ".rst", ".adoc"}
CODE_SUFFIXES = {".py", ".ts", ".tsx", ".js", ".jsx", ".rs", ".go", ".java"}


class StructureError(ValueError):
    pass


class Placement(TypedDict):
    path: str
    status: str
    suggestion: str | None
    examples: list[str]
    instruction_files: list[str]
    reason: str


def _relative(raw: str) -> PurePosixPath:
    normalized = raw.replace("\\", "/")
    parts = normalized.split("/")
    if (
        not raw
        or len(raw) > 512
        or PureWindowsPath(raw).drive
        or any(p in {"", ".", ".."} for p in parts)
        or any(ord(c) < 32 or ord(c) == 127 for c in raw)
        or any(p.casefold() == ".git" for p in parts)
    ):
        raise StructureError("expected a bounded repository-relative file path")
    return PurePosixPath(normalized)


def _role(path: PurePosixPath) -> str:
    name = path.name.lower()
    suffix = path.suffix.lower()
    if suffix in CODE_SUFFIXES and (
        name.startswith("test_")
        or name.endswith(("_test.py", "_test.go"))
        or ".test." in name
        or ".spec." in name
        or any(part.lower() in {"tests", "test", "__tests__"} for part in path.parts[:-1])
    ):
        return "test"
    if suffix in DOC_SUFFIXES:
        return "docs"
    if suffix in CODE_SUFFIXES:
        return "source"
    return "unknown"


def _scopes(paths: Sequence[PurePosixPath]) -> set[PurePosixPath]:
    roots = {PurePosixPath(".")}
    for path in paths:
        if path.name in MANIFESTS:
            roots.add(path.parent)
        if len(path.parts) >= 3 and path.parts[0] in PACKAGE_CONTAINERS:
            roots.add(PurePosixPath(*path.parts[:2]))
    return roots


def _scope(path: PurePosixPath, roots: set[PurePosixPath]) -> PurePosixPath:
    return next((parent for parent in path.parents if parent in roots), PurePosixPath("."))


def _root_doc(path: PurePosixPath, root: PurePosixPath) -> bool:
    return path.parent == root and path.stem.lower() in {
        "readme",
        "changelog",
        "license",
        "contributing",
        "security",
        "agents",
        "todo",
        "code_of_conduct",
        "governance",
    }


def _collides(path: PurePosixPath, indexed: Sequence[PurePosixPath]) -> bool:
    key = path.as_posix().casefold()
    for other in indexed:
        other_key = other.as_posix().casefold()
        if key == other_key or key.startswith(other_key + "/") or other_key.startswith(key + "/"):
            return True
    return False


def _decision(
    path: PurePosixPath,
    status: str,
    reason: str,
    examples: list[str] | None = None,
    suggestion: str | None = None,
) -> Placement:
    return {
        "path": path.as_posix(),
        "status": status,
        "suggestion": suggestion,
        "examples": examples or [],
        "instruction_files": [],
        "reason": reason,
    }


def review_paths(
    tracked: Sequence[str], planned: Sequence[str], *, blocked: Sequence[str] = ()
) -> list[Placement]:
    if not 1 <= len(planned) <= MAX_PATHS or len(tracked) > MAX_TRACKED:
        raise StructureError("too many planned or indexed paths, or none supplied")
    indexed = sorted({_relative(item) for item in tracked}, key=lambda p: p.as_posix())
    excluded = [_relative(item) for item in blocked]
    all_paths = indexed + excluded
    results: list[Placement] = []
    proposed = [_relative(item) for item in planned]
    roots = _scopes([*indexed, *proposed])
    for index, path in enumerate(proposed):
        if _collides(path, all_paths) or _collides(
            path, proposed[:index] + proposed[index + 1 :]
        ):
            results.append(
                _decision(path, "uncertain", "path conflicts with indexed or planned path")
            )
            continue
        role = _role(path)
        if role == "unknown":
            results.append(_decision(path, "uncertain", "no supported file role"))
            continue
        scope = _scope(path, roots)
        peers = [
            p
            for p in indexed
            if _scope(p, roots) == scope
            and _role(p) == role
            and p.suffix.lower() == path.suffix.lower()
            and not (role == "docs" and _root_doc(p, scope))
        ]
        same = [p.as_posix() for p in peers if p.parent == path.parent]
        if same:
            results.append(_decision(path, "aligned", "existing peers in this directory", same[:3]))
            continue
        # Root documentation names commonly have a defined role; never move them.
        if role == "docs" and _root_doc(path, scope):
            results.append(
                _decision(path, "uncertain", "root documentation is intentional or unclear")
            )
            continue
        parents = {p.parent for p in peers}
        if len(parents) != 1:
            results.append(
                _decision(path, "uncertain", "no unique peer directory within this package")
            )
            continue
        target = next(iter(parents)) / path.name
        if _collides(target, all_paths) or _collides(target, [p for p in proposed if p != path]):
            results.append(_decision(path, "uncertain", "suggested path would collide"))
            continue
        results.append(
            _decision(
                path,
                "suggestion",
                "unique peer directory within this package",
                [p.as_posix() for p in peers[:3]],
                target.as_posix(),
            )
        )
    suggestions = [item["suggestion"] for item in results if item["suggestion"] is not None]
    for item in results:
        suggested = item["suggestion"]
        if (
            suggested is not None
            and sum(s.casefold() == suggested.casefold() for s in suggestions) > 1
        ):
            item["status"] = "uncertain"
            item["suggestion"] = None
            item["reason"] = "suggestions collide"
    # List applicable tracked instruction files for both the original and suggested
    # paths. Their contents are deliberately not read or interpreted by this tool.
    instruction_paths = [p for p in indexed if p.name == "AGENTS.md"]
    for item in results:
        parents = set(PurePosixPath(item["path"]).parents)
        if item["suggestion"] is not None:
            parents.update(PurePosixPath(item["suggestion"]).parents)
        item["instruction_files"] = [
            p.as_posix()
            for p in sorted(instruction_paths, key=lambda p: (len(p.parts), p.as_posix()))
            if p.parent in parents
        ]
    return results


def review_repository(project: Path, planned: Sequence[str]) -> list[Placement]:
    # Validate user input before touching Git; do not read file contents or follow symlinks.
    for item in planned:
        _relative(item)
    if not 1 <= len(planned) <= MAX_PATHS:
        raise StructureError("supply one to twenty planned file paths")
    try:
        root = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=project,
            capture_output=True,
            check=True,
            timeout=5,
        ).stdout.decode("utf-8")
        if Path(root.rstrip("\r\n")).resolve() != project.resolve():
            raise StructureError("choose the Git repository root with --project")
        raw = subprocess.run(
            ["git", "ls-files", "--cached", "--stage", "-z"],
            cwd=project,
            capture_output=True,
            check=True,
            timeout=5,
        ).stdout
        if len(raw) > MAX_INDEX_BYTES:
            raise StructureError("Git index exceeds review limit")
        tracked, blocked = [], []
        for entry in raw.decode("utf-8").split("\0"):
            if not entry:
                continue
            metadata, path = entry.split("\t", 1)
            mode, _, stage = metadata.split()
            if mode not in {"100644", "100755"} or stage != "0":
                blocked.append(path)
            else:
                tracked.append(path)
        if len(tracked) + len(blocked) > MAX_TRACKED:
            raise StructureError("Git index exceeds review limit")
    except (OSError, UnicodeError, subprocess.SubprocessError) as exc:
        raise StructureError("could not read local Git index") from exc
    return review_paths(tracked, planned, blocked=blocked)
