from pathlib import Path

import pytest

from scripts import benchmark_repository as benchmark


def test_cold_repository_trial_rejects_leftover_cache(tmp_path: Path) -> None:
    assert benchmark.check_cache_preparation(tmp_path) is False
    cache = tmp_path / ".ai" / "cache"
    cache.mkdir(parents=True)
    (cache / "semantic-index.json").touch()
    with pytest.raises(ValueError, match="existing cache state"):
        benchmark.check_cache_preparation(tmp_path)


def test_warm_repository_trial_requires_both_indexes(tmp_path: Path) -> None:
    benchmark.write(tmp_path / benchmark.WARM_RECEIPT, "warmup complete\n")
    cache = tmp_path / ".ai" / "cache"
    cache.mkdir()
    (cache / "repository-index.json").touch()
    with pytest.raises(ValueError, match="did not populate both"):
        benchmark.check_cache_preparation(tmp_path)
    (cache / "semantic-index.json").touch()
    assert benchmark.check_cache_preparation(tmp_path) is True


def test_repository_trial_rejects_leftover_evidence(tmp_path: Path) -> None:
    benchmark.write(tmp_path / benchmark.EVIDENCE, "{}")
    with pytest.raises(ValueError, match="fresh reset"):
        benchmark.check_cache_preparation(tmp_path)
