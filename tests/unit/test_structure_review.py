from __future__ import annotations

import json
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from ai_dev_tools.cli import main
from ai_dev_tools.runners.structure_review import StructureError, review_paths


@pytest.mark.parametrize(
    "path",
    [
        "../test_new.py",
        "/test_new.py",
        "C:\\test_new.py",
        ".git/a.py",
        "a/../b.py",
        "a//b.py",
        "a\x00b.py",
    ],
)
def test_reject_invalid_path(path: str) -> None:
    with pytest.raises(StructureError):
        review_paths(["tests/test_a.py"], [path])


def test_unique_directory_and_aligned() -> None:
    tracked = ["tests/test_a.py", "tests/test_b.py", "docs/guide.md"]
    first, second = review_paths(tracked, ["test_new.py", "docs/new.md"])
    assert first["suggestion"] == "tests/test_new.py"
    assert first["examples"] == ["tests/test_a.py", "tests/test_b.py"]
    assert second["status"] == "aligned"
    assert second["suggestion"] is None


def test_ambiguity_and_collision() -> None:
    result = review_paths(["tests/unit/test_a.py", "tests/integration/test_b.py"], ["test_new.py"])
    assert result[0]["status"] == "uncertain"
    result = review_paths(["tests/test_a.py"], ["test_A.py", "tests/test_A.py"])
    assert all(item["suggestion"] is None for item in result)


def test_packages_never_cross() -> None:
    tracked = [
        "packages/a/package.json",
        "packages/a/tests/test_a.py",
        "packages/b/package.json",
        "packages/b/tests/test_b.py",
    ]
    a, b, new = review_paths(
        tracked, ["packages/a/test_one.py", "packages/b/test_two.py", "packages/c/test_three.py"]
    )
    assert a["suggestion"] == "packages/a/tests/test_one.py"
    assert b["suggestion"] == "packages/b/tests/test_two.py"
    assert new["status"] == "uncertain"


def test_blocked_symlink_and_root_document() -> None:
    a, b = review_paths(["docs/guide.md"], ["linked/new.md", "README.md"], blocked=["linked"])
    assert a["status"] == b["status"] == "uncertain"


def _git(root: Path, *args: str) -> bytes:
    return subprocess.check_output(["git", *args], cwd=root)


def test_cli_read_only(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _git(tmp_path, "init", "-q")
    (tmp_path / "tests").mkdir()
    tracked = tmp_path / "tests/test_a.py"
    tracked.write_text("# fixture only\n", encoding="utf-8")
    (tmp_path / "AGENTS.md").write_text("# Test fixture\n", encoding="utf-8")
    _git(tmp_path, "add", "tests/test_a.py", "AGENTS.md")
    before = _git(tmp_path, "status", "--porcelain=v1", "-z")
    index_before = (tmp_path / ".git/index").read_bytes()
    with patch("ai_dev_tools.community.start_background_autoflush") as autoflush:
        code = main(["--project", str(tmp_path), "--json", "structure", "review", "test_b.py"])
    autoflush.assert_not_called()
    output = json.loads(capsys.readouterr().out)
    assert code == 0
    assert output["reviews"][0]["suggestion"] == "tests/test_b.py"
    assert output["reviews"][0]["instruction_files"] == ["AGENTS.md"]
    assert _git(tmp_path, "status", "--porcelain=v1", "-z") == before
    assert (tmp_path / ".git/index").read_bytes() == index_before
    assert not (tmp_path / "tests/test_b.py").exists()
    assert not (tmp_path / ".ai").exists()


def test_two_suggestions_for_same_destination_are_refused() -> None:
    result = review_paths(["tests/test_a.py"], ["other/test_new.py", "misc/test_new.py"])
    assert all(item["status"] == "uncertain" and item["suggestion"] is None for item in result)


def test_planned_path_limit() -> None:
    with pytest.raises(StructureError):
        review_paths([], [f"test_{i}.py" for i in range(21)])


def test_root_readme_does_not_make_docs_ambiguous() -> None:
    result = review_paths(
        ["README.md", "CHANGELOG.md", "TODO.md", "docs/guide.md"], ["new-guide.md"]
    )
    assert result[0]["suggestion"] == "docs/new-guide.md"


def test_planned_file_cannot_also_be_a_directory() -> None:
    result = review_paths(
        ["tests/test_a.py"], ["tests/test_new.py", "TESTS/test_new.py/child.py"]
    )
    assert all(item["status"] == "uncertain" and item["suggestion"] is None for item in result)


def test_guidance_lists_only_applicable_tracked_instruction_paths() -> None:
    result = review_paths(
        [
            "AGENTS.md",
            "packages/a/package.json",
            "packages/a/AGENTS.md",
            "packages/a/tests/AGENTS.md",
            "packages/a/tests/test_a.py",
            "packages/b/AGENTS.md",
        ],
        ["packages/a/test_new.py"],
    )[0]
    assert result["suggestion"] == "packages/a/tests/test_new.py"
    assert result["instruction_files"] == [
        "AGENTS.md",
        "packages/a/AGENTS.md",
        "packages/a/tests/AGENTS.md",
    ]
