from __future__ import annotations

import json
from pathlib import Path

import pytest

from ai_dev_tools.models.report import Artifact, Report
from ai_dev_tools.runners import benchmark
from ai_dev_tools.runners.benchmark import (
    compare_benchmarks,
    gate_benchmarks,
    run_benchmark_corpus,
)
from ai_dev_tools.utils.subprocess import CommandResult


def _run(path: Path, variant: str, *, seconds: float, tokens: float) -> None:
    statistics = {
        "median_seconds": seconds,
        "median_time_to_actionable_result_seconds": seconds,
        "median_agent_visible_bytes": tokens * 4,
        "median_estimated_tokens": tokens,
        "median_commands": 1,
        "median_iterations": 1,
        "median_files_read": 2,
        "median_selection_precision": 1.0,
        "median_selection_recall": 1.0,
        "total_false_negative_items": 0,
    }
    payload = {
        "command": f"benchmark run --variant {variant}",
        "status": "success",
        "summary": {
            "suite": "fixture",
            "fixture_version": "1",
            "cache_state": "cold",
            "variant": variant,
            "correct_trials": 1,
            "trials": [{"outcome_signature": "same"}],
            "statistics": statistics,
        },
    }
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_benchmark_gate_enforces_efficiency_and_quality_thresholds(tmp_path: Path) -> None:
    baseline = tmp_path / "baseline.json"
    candidate = tmp_path / "candidate.json"
    _run(baseline, "baseline", seconds=10, tokens=100)
    _run(candidate, "ai-dev", seconds=11, tokens=100)

    passed = gate_benchmarks(tmp_path, baseline, candidate)
    assert passed.status == "success"
    assert passed.summary["passed"] is True
    assert passed.summary["decision"] == "keep_baseline"
    assert passed.summary["automatic_rollback"] is False

    _run(candidate, "ai-dev", seconds=11, tokens=120)
    failed = gate_benchmarks(tmp_path, baseline, candidate)
    assert failed.status == "failed"
    assert failed.summary["checks"]["token_regression"] is False
    assert failed.summary["decision"] == "rollback_candidate"
    assert failed.summary["rollback_advised"] is True

    _run(candidate, "ai-dev", seconds=11, tokens=90)
    reduced = gate_benchmarks(tmp_path, baseline, candidate, min_token_reduction=15)
    assert reduced.status == "failed"
    assert reduced.summary["checks"]["token_reduction"] is False

    _run(candidate, "ai-dev", seconds=11, tokens=80)
    reduced = gate_benchmarks(tmp_path, baseline, candidate, min_token_reduction=15)
    assert reduced.status == "success"


def test_gate_advises_adoption_only_for_faster_lower_token_candidate(
    tmp_path: Path,
) -> None:
    baseline = tmp_path / "baseline.json"
    candidate = tmp_path / "candidate.json"
    _run(baseline, "baseline", seconds=10, tokens=100)
    _run(candidate, "ai-dev", seconds=8, tokens=75)

    report = gate_benchmarks(tmp_path, baseline, candidate, min_token_reduction=20)

    assert report.status == "success"
    assert report.summary["decision"] == "adopt_candidate"
    assert report.summary["requires_human_approval"] is True


def test_gate_requires_usage_on_both_sides_and_checks_output_tokens(tmp_path: Path) -> None:
    baseline, candidate = (tmp_path / name for name in ("baseline.json", "candidate.json"))
    _run(baseline, "baseline", seconds=10, tokens=100)
    _run(candidate, "ai-dev", seconds=10, tokens=100)

    def add_usage(path: Path, output_tokens: int) -> None:
        data = json.loads(path.read_text(encoding="utf-8"))
        data["summary"]["trials"][0].update(
            provider_usage="provider_reported",
            reported_input_tokens=80,
            reported_output_tokens=output_tokens,
        )
        data["summary"]["statistics"].update(
            reported_token_trials=1,
            median_reported_input_tokens=80,
            median_reported_output_tokens=output_tokens,
        )
        path.write_text(json.dumps(data), encoding="utf-8")

    add_usage(candidate, 80)
    missing = gate_benchmarks(tmp_path, baseline, candidate, require_reported_tokens=True)
    assert missing.status == "failed"
    assert missing.summary["checks"]["reported_tokens"] is False

    add_usage(baseline, 40)
    larger = gate_benchmarks(tmp_path, baseline, candidate, require_reported_tokens=True)
    assert larger.status == "failed"
    assert larger.summary["checks"]["reported_token_regression"] is False

    add_usage(candidate, 40)
    assert gate_benchmarks(tmp_path, baseline, candidate, require_reported_tokens=True).status == (
        "success"
    )

    add_usage(baseline, 0)
    assert gate_benchmarks(tmp_path, baseline, candidate, require_reported_tokens=True).status == (
        "failed"
    )
    add_usage(candidate, 0)
    assert gate_benchmarks(tmp_path, baseline, candidate, require_reported_tokens=True).status == (
        "success"
    )


def test_corpus_runs_every_suite_and_aggregates_gates(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    manifest = tmp_path / "corpus.json"
    manifest.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "suites": ["one.json", "two.json"],
                "thresholds": {"min_recall": 0.9},
            }
        ),
        encoding="utf-8",
    )

    def fake_run(root: Path, suite: Path, variant: str, **kwargs: object) -> Report:
        report = Report(command=f"benchmark run --variant {variant}", project_root=root)
        report.artifacts.append(Artifact(str(root / f"{suite.stem}-{variant}.json"), "json", "run"))
        return report

    def fake_gate(root: Path, baseline: Path, candidate: Path, **kwargs: object) -> Report:
        report = Report(command="benchmark gate", project_root=root)
        report.summary = {"passed": True, "checks": {"recall": True}}
        return report

    monkeypatch.setattr(benchmark, "run_benchmark", fake_run)
    monkeypatch.setattr(benchmark, "gate_benchmarks", fake_gate)
    report = run_benchmark_corpus(tmp_path, manifest, trials=1)

    assert report.status == "success"
    assert report.summary["suite_count"] == 2


def test_corpus_rejects_invalid_manifest(tmp_path: Path) -> None:
    manifest = tmp_path / "corpus.json"
    manifest.write_text('{"schema_version":"2"}', encoding="utf-8")
    report = run_benchmark_corpus(tmp_path, manifest)
    assert report.status == "invalid_configuration"


def test_gate_rejects_invalid_thresholds_and_incomparable_runs(tmp_path: Path) -> None:
    missing = tmp_path / "missing.json"
    invalid = gate_benchmarks(tmp_path, missing, missing, min_recall=2)
    assert invalid.status == "invalid_configuration"

    baseline = tmp_path / "baseline.json"
    candidate = tmp_path / "candidate.json"
    _run(baseline, "baseline", seconds=1, tokens=1)
    _run(candidate, "ai-dev", seconds=1, tokens=1)
    payload = json.loads(candidate.read_text())
    payload["summary"]["trials"][0]["outcome_signature"] = "different"
    candidate.write_text(json.dumps(payload), encoding="utf-8")
    failed = gate_benchmarks(tmp_path, baseline, candidate)
    assert failed.status == "failed"
    assert failed.summary["reason_code"] == "BENCHMARK_EQUIVALENCE_FAILED"


def test_corpus_reports_failed_suite_gate(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    manifest = tmp_path / "corpus.json"
    manifest.write_text(
        json.dumps({"schema_version": "1.0", "suites": ["one.json"], "thresholds": {}}),
        encoding="utf-8",
    )

    def fake_run(root: Path, suite: Path, variant: str, **kwargs: object) -> Report:
        report = Report(command=f"benchmark run --variant {variant}", project_root=root)
        report.artifacts.append(Artifact(str(root / f"{variant}.json"), "json", "run"))
        return report

    def fake_gate(root: Path, baseline: Path, candidate: Path, **kwargs: object) -> Report:
        report = Report(command="benchmark gate", project_root=root, status="failed")
        report.summary = {"passed": False, "checks": {"time_regression": False}}
        return report

    monkeypatch.setattr(benchmark, "run_benchmark", fake_run)
    monkeypatch.setattr(benchmark, "gate_benchmarks", fake_gate)
    report = run_benchmark_corpus(tmp_path, manifest, trials=1)
    assert report.status == "failed"
    assert report.issues[0].code == "CORPUS_REGRESSION"


@pytest.mark.parametrize("side", ["baseline", "ai-dev"])
@pytest.mark.parametrize("missing", ["input_tokens", "output_tokens", "legacy"])
def test_gate_rejects_ambiguous_usage_on_either_side(
    tmp_path: Path, side: str, missing: str
) -> None:
    baseline, candidate = (tmp_path / name for name in ("baseline.json", "candidate.json"))
    for variant, path in (("baseline", baseline), ("ai-dev", candidate)):
        _run(path, variant, seconds=10, tokens=100)
        counts = {"input_tokens": 80, "output_tokens": 40}
        if variant == side and missing != "legacy":
            del counts[missing]
        command = CommandResult(["driver"], 0, "", "", 1.0)
        execution = CommandResult(
            ["driver"], 0, "", benchmark.METRICS_PREFIX + json.dumps(counts), 1.0
        )
        row = benchmark._trial_row(1, command, execution, command)
        if variant == side and missing == "legacy":
            del row["provider_usage"]
        data = json.loads(path.read_text(encoding="utf-8"))
        data["summary"]["trials"][0].update(row, outcome_signature="same")
        # Simulate an unreliable historical aggregate even when a counter is absent.
        data["summary"]["statistics"].update(
            reported_token_trials=1,
            median_reported_input_tokens=counts.get("input_tokens", 0),
            median_reported_output_tokens=counts.get("output_tokens", 0),
        )
        path.write_text(json.dumps(data), encoding="utf-8")

    result = gate_benchmarks(tmp_path, baseline, candidate, require_reported_tokens=True)
    assert result.status == "failed"
    assert result.summary["checks"]["reported_tokens"] is False
    assert result.summary["checks"]["reported_token_regression"] is False
    assert gate_benchmarks(tmp_path, baseline, candidate).status == "success"


@pytest.mark.parametrize("legacy_side", ["baseline", "ai-dev", "both"])
def test_comparison_requires_warmup_inclusive_timing_for_primed_runs(
    tmp_path: Path, legacy_side: str
) -> None:
    baseline, candidate = (tmp_path / name for name in ("baseline.json", "candidate.json"))
    for variant, path in (("baseline", baseline), ("ai-dev", candidate)):
        _run(path, variant, seconds=10, tokens=100)
        data = json.loads(path.read_text(encoding="utf-8"))
        data["summary"].update(cache_state="warm", cache_preparation="reset_and_warmup")
        if legacy_side not in (variant, "both"):
            data["summary"]["timing_basis"] = benchmark.TIMING_BASIS
        path.write_text(json.dumps(data), encoding="utf-8")

    result = compare_benchmarks(tmp_path, baseline, candidate)
    assert result.status == "invalid_configuration"
    assert "Re-run primed benchmarks" in result.summary["message"]
