from pathlib import Path
from typing import cast

from ai_dev_tools.cache.repository import read_repository_index, update_repository_index
from ai_dev_tools.cache.validation import (
    load_validation_result,
    prune_validation_cache,
    store_validation_result,
    validation_cache_key,
    validation_cache_stats,
)
from ai_dev_tools.runners.cache import run_cache
from ai_dev_tools.runners.index import run_index
from ai_dev_tools.utils.subprocess import CommandResult


def test_repository_index_reuses_unchanged_hashes_and_detects_changes(tmp_path: Path) -> None:
    source = tmp_path / "source.py"
    source.write_text("one\n", encoding="utf-8")

    first = update_repository_index(tmp_path)
    assert first["summary"] == {
        "files": 1,
        "hashed": 1,
        "reused": 0,
        "removed": 0,
        "graph_edges": 0,
    }

    second = update_repository_index(tmp_path)
    assert second["summary"] == {
        "files": 1,
        "hashed": 0,
        "reused": 1,
        "removed": 0,
        "graph_edges": 0,
    }

    source.write_text("different size\n", encoding="utf-8")
    third = update_repository_index(tmp_path)
    assert third["summary"] == {
        "files": 1,
        "hashed": 1,
        "reused": 0,
        "removed": 0,
        "graph_edges": 0,
    }
    assert read_repository_index(tmp_path)["entries"] == third["entries"]


def test_repository_index_reports_removed_files(tmp_path: Path) -> None:
    source = tmp_path / "source.py"
    source.write_text("one\n", encoding="utf-8")
    update_repository_index(tmp_path)
    source.unlink()

    result = update_repository_index(tmp_path)

    assert result["summary"] == {
        "files": 0,
        "hashed": 0,
        "reused": 0,
        "removed": 1,
        "graph_edges": 0,
    }


def test_repository_index_ignores_named_virtualenvs(tmp_path: Path) -> None:
    venv_dir = tmp_path / ".venv-release" / "lib"
    venv_dir.mkdir(parents=True)
    (venv_dir / "pkg.py").write_text("code\n", encoding="utf-8")
    source = tmp_path / "main.py"
    source.write_text("print(1)\n", encoding="utf-8")
    result = update_repository_index(tmp_path)
    entries = cast(list[dict[str, object]], result["entries"])
    paths = [entry["path"] for entry in entries]
    assert "main.py" in paths
    assert not any(".venv-release" in str(p) for p in paths)



def test_validation_cache_requires_exact_key_and_only_stores_success(tmp_path: Path) -> None:
    index = update_repository_index(tmp_path)
    command = ["python", "--version"]
    key = validation_cache_key(index["entries"], command, "")
    result = CommandResult(command, 0, "Python", "", 0.25)

    assert store_validation_result(tmp_path, key, result) is not None
    cached = load_validation_result(tmp_path, key, command)
    assert cached is not None
    assert cached.cached is True
    assert cached.duration_seconds == 0.0
    assert load_validation_result(tmp_path, key, ["python", "-V"]) is None

    failed = CommandResult(command, 1, "", "failed", 0.25)
    assert store_validation_result(tmp_path, "failed", failed) is None


def test_validation_cache_prunes_oldest_entries_to_bounds(tmp_path: Path) -> None:
    directory = tmp_path / ".ai" / "cache" / "checks"
    directory.mkdir(parents=True)
    for index in range(3):
        (directory / f"{index}.json").write_text("x" * (index + 1), encoding="utf-8")

    result = prune_validation_cache(tmp_path, max_entries=2, max_bytes=10)

    assert result["entries"] == 2
    assert result["removed"] == 1
    assert validation_cache_stats(tmp_path)["entries"] == 2


def test_index_runner_supports_status_update_and_rebuild(tmp_path: Path) -> None:
    missing = run_index(tmp_path, "status")
    assert missing.status == "partial"
    assert missing.summary["indexed"] is False
    assert missing.summary["reason_code"] == "INDEX_MISSING"

    (tmp_path / "file.txt").write_text("content", encoding="utf-8")
    updated = run_index(tmp_path, "update")
    assert updated.status == "success"
    assert updated.summary["hashed"] == 1
    assert updated.artifacts[0].kind == "repository-index"

    status = run_index(tmp_path, "status")
    assert status.summary["indexed"] is True
    rebuilt = run_index(tmp_path, "rebuild")
    assert rebuilt.summary["hashed"] == 1


def test_cache_runner_reports_prunes_and_clears(tmp_path: Path) -> None:
    directory = tmp_path / ".ai" / "cache" / "checks"
    directory.mkdir(parents=True)
    (directory / "entry.json").write_text("{}", encoding="utf-8")

    status = run_cache(tmp_path, "status")
    assert status.summary["validation_cache"]["entries"] == 1
    assert run_cache(tmp_path, "prune").summary["validation_cache"]["entries"] == 1
    cleared = run_cache(tmp_path, "clear")
    assert cleared.summary["validation_cache"]["removed"] == 1


def test_repository_index_builds_and_reuses_impact_graph(tmp_path: Path) -> None:
    source = tmp_path / "src" / "service.py"
    test = tmp_path / "tests" / "test_service.py"
    source.parent.mkdir()
    test.parent.mkdir()
    source.write_text("VALUE = 1\n", encoding="utf-8")
    test.write_text("from src.service import VALUE\n", encoding="utf-8")

    first = update_repository_index(tmp_path)
    second = update_repository_index(tmp_path)
    first_graph = cast(list[dict[str, str]], first["graph"])
    second_graph = cast(list[dict[str, str]], second["graph"])

    assert {(edge["from"], edge["to"], edge["kind"]) for edge in first_graph} >= {
        ("src/service.py", "tests/test_service.py", "test")
    }
    assert second_graph == first_graph
    second_summary = cast(dict[str, object], second["summary"])
    assert cast(int, second_summary["graph_edges"]) >= 1


def test_impact_graph_extracts_python_js_rust_and_reuses_edges(tmp_path: Path) -> None:
    from ai_dev_tools.cache.graph import build_impact_graph, related_tests, shortest_reason_paths

    files = {
        "src/app.py": "import util\n",
        "util.py": "VALUE = 1\n",
        "web/app.ts": "import {value} from './util'\n",
        "web/util.ts": "export const value = 1\n",
        "rust/main.rs": "mod helper;\n",
        "rust/helper.rs": "pub fn helper() {}\n",
        "tests/test_app.py": "def test_app(): pass\n",
    }
    for relative, text in files.items():
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    graph = build_impact_graph(tmp_path, set(files))
    edges = {(edge["from"], edge["to"], edge["kind"]) for edge in graph}

    assert ("src/app.py", "util.py", "import") in edges
    assert ("web/app.ts", "web/util.ts", "import") in edges
    assert ("rust/main.rs", "rust/helper.rs", "import") in edges
    assert related_tests(graph, ["src/app.py"]) == ["tests/test_app.py"]
    assert related_tests("invalid", ["src/app.py"]) == []
    paths = shortest_reason_paths(
        graph,
        ["src/app.py"],
        selected_files=["util.py"],
        changed_symbols=[{"path": "src/app.py", "name": "run"}],
        selected_tests=["tests/test_app.py"],
        selected_commands=[["pytest", "tests/test_app.py"]],
        selection_reason_code="CHANGED_DIRECT_TEST_MATCH",
    )
    by_target = {item["target"]: item for item in paths}
    util_steps = cast(list[dict[str, object]], by_target["util.py"]["steps"])
    command_steps = cast(
        list[dict[str, object]], by_target["pytest tests/test_app.py"]["steps"]
    )
    assert [step["value"] for step in util_steps] == [
        "src/app.py",
        "util.py",
    ]
    assert by_target["src/app.py#run"]["target_kind"] == "symbol"
    assert command_steps[-1]["kind"] == "check"

    reused = build_impact_graph(
        tmp_path,
        set(files),
        reused_paths={"src/app.py"},
        previous_edges=graph,
    )
    assert ("src/app.py", "util.py", "import") in {
        (edge["from"], edge["to"], edge["kind"]) for edge in reused
    }


def test_impact_graph_tracks_configuration_generated_code_and_reverse_dependents(
    tmp_path: Path,
) -> None:
    from ai_dev_tools.cache.graph import build_impact_graph, shortest_reason_paths

    files = {
        "pyproject.toml": "[project]\nname='demo'\n",
        "schema.proto": "message Item {}\n",
        "src/generated.py": "# generated from ../schema.proto\nVALUE = 1\n",
        "src/consumer.py": "from src.generated import VALUE\n",
        "tests/test_consumer.py": "from src.consumer import VALUE\n",
    }
    for relative, content in files.items():
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    graph = build_impact_graph(tmp_path, set(files))
    edges = {(edge["from"], edge["to"], edge["kind"]) for edge in graph}
    paths = shortest_reason_paths(
        graph,
        ["schema.proto"],
        selected_files=["src/generated.py", "src/consumer.py"],
    )
    by_target = {item["target"]: item for item in paths}

    assert ("pyproject.toml", "src/consumer.py", "configuration") in edges
    assert ("schema.proto", "src/generated.py", "generated") in edges
    assert by_target["src/generated.py"]["reason_code"] == "GENERATED_RELATIONSHIP"
    assert by_target["src/consumer.py"]["reason_code"] == "DEPENDENT_FILE"


def test_impact_graph_reads_each_source_file_once(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from ai_dev_tools.cache.graph import build_impact_graph

    app_py = tmp_path / "src" / "app.py"
    app_py.parent.mkdir(parents=True, exist_ok=True)
    app_py.write_text("# source: ../schema.json\nimport os\n", encoding="utf-8")

    schema_json = tmp_path / "schema.json"
    schema_json.write_text("{}", encoding="utf-8")

    real_read_text = Path.read_text
    read_counts: dict[str, int] = {}

    def spy_read_text(self: Path, *args, **kwargs) -> str:  # type: ignore[no-untyped-def]
        key = self.name
        read_counts[key] = read_counts.get(key, 0) + 1
        return real_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", spy_read_text)
    files = {"src/app.py", "schema.json"}
    graph = build_impact_graph(tmp_path, files)

    assert read_counts.get("app.py") == 1
    assert any(edge["from"] == "schema.json" and edge["to"] == "src/app.py" for edge in graph)


def test_write_json_uses_unique_temp_file(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from ai_dev_tools.cache import repository as repo_mod

    created_temp_files: list[str] = []
    real_write_text = Path.write_text

    def spy_write_text(self: Path, *args, **kwargs) -> int:  # type: ignore[no-untyped-def]
        if ".tmp" in self.name:
            created_temp_files.append(self.name)
        return real_write_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", spy_write_text)

    target_path = tmp_path / "cache.json"
    repo_mod._write_json(target_path, {"key": "val1"})
    repo_mod._write_json(target_path, {"key": "val2"})

    assert len(created_temp_files) == 2
    # Ensure temporary filenames are distinct (PID and timestamp)
    assert created_temp_files[0] != created_temp_files[1]
    assert target_path.is_file()


def test_parallel_hashing_preserves_deterministic_order_and_content(tmp_path: Path) -> None:
    import hashlib

    expected_digests: dict[str, str] = {}
    for i in range(12):
        name = f"file_{i:02d}.txt"
        content = f"content for {i} with some extra padding to test hashing"
        (tmp_path / name).write_text(content, encoding="utf-8")
        expected_digests[name] = hashlib.sha256(content.encode("utf-8")).hexdigest()

    result = update_repository_index(tmp_path, rebuild=True)
    summary = result["summary"]
    assert isinstance(summary, dict)
    assert summary["hashed"] == 12
    assert summary["reused"] == 0

    entries = result["entries"]
    assert isinstance(entries, list)
    assert len(entries) == 12

    paths = [e["path"] for e in entries]
    assert paths == sorted(paths)

    for entry in entries:
        assert entry["sha256"] == expected_digests[entry["path"]]

    # Warm run should reuse all precomputed digests
    warm_result = update_repository_index(tmp_path, rebuild=False)
    warm_summary = warm_result["summary"]
    assert isinstance(warm_summary, dict)
    assert warm_summary["hashed"] == 0
    assert warm_summary["reused"] == 12
    assert warm_result["entries"] == entries


def test_cargo_workspace_validation_cache_covers_workspace_inputs(tmp_path: Path) -> None:
    for name in ("rates", "orders"):
        crate = tmp_path / "crates" / name
        crate.mkdir(parents=True)
        (crate / "Cargo.toml").write_text(f'[package]\nname="{name}"\n', encoding="utf-8")
    manifest = tmp_path / "Cargo.toml"
    manifest.write_text('[workspace]\nmembers=["crates/*"]\n', encoding="utf-8")
    command = ["cargo", "test"]
    first = update_repository_index(tmp_path)["entries"]
    old = validation_cache_key(first, command, "crates/orders")
    assert old != validation_cache_key(first, command, "crates/rates")
    assert old == validation_cache_key(first, command, "crates/orders")
    manifest.write_text('[workspace]\nmembers=["crates/*"]\nresolver="2"\n', encoding="utf-8")
    second = update_repository_index(tmp_path)["entries"]
    after_manifest = validation_cache_key(second, command, "crates/orders")
    assert old != after_manifest
    rates = tmp_path / "crates/rates/Cargo.toml"
    rates.write_text('[package]\nname="rates"\nversion="0.2.0"\n', encoding="utf-8")
    third = update_repository_index(tmp_path)["entries"]
    assert after_manifest != validation_cache_key(third, command, "crates/orders")
    # Other tools need not lose their existing workspace-local cache keys.
    assert validation_cache_key(first, ["pytest"], "crates/orders") == validation_cache_key(
        third, ["pytest"], "crates/orders"
    )
