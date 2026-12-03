from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from scripts import benchmark_real_agent as benchmark


@pytest.mark.parametrize(
    ("variant", "extra_edit", "expected"),
    [
        ("baseline", "", 0),
        ("ai-dev", "", 0),
        ("baseline", "Path('extra.txt').touch()", 1),
        ("baseline", "Path('other').mkdir()", 1),
        ("baseline", "Path('pyproject.toml').write_text('changed')", 1),
        ("baseline", "Path('pyproject.toml').unlink()", 1),
        ("baseline", "source.write_text(original)", 1),
        (
            "baseline",
            "source.write_text(source.read_text().replace('max(value, 0)', 'max(value, -100)'))",
            1,
        ),
    ],
)
def test_first_final_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, variant: str, extra_edit: str, expected: int
) -> None:
    fixture = tmp_path / "fixture"
    monkeypatch.setattr(benchmark, "FIXTURE", fixture)
    monkeypatch.setattr(sys, "argv", ["benchmark_real_agent.py", "reset"])
    assert benchmark.main() == 0
    script = (
        "from pathlib import Path\n"
        "source = Path('src/pricing.py')\n"
        "original = source.read_text()\n"
        "source.write_text(original.replace('return subtotal - tax', 'return subtotal + tax'))\n"
        f"{extra_edit}\n"
    )
    config = tmp_path / "config.json"
    config.write_text(json.dumps({variant: [sys.executable, "-c", script]}), encoding="utf-8")
    monkeypatch.setenv("AI_DEV_BENCHMARK_AGENT_CONFIG", str(config))

    assert benchmark.run_trial(variant) == 0
    assert benchmark.validate() == expected
    if extra_edit != "source.write_text(original)":
        assert benchmark.run_trial(variant) == 1


def test_first_final_rejects_replaced_source_link(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = tmp_path / "fixture"
    monkeypatch.setattr(benchmark, "FIXTURE", fixture)
    monkeypatch.setattr(sys, "argv", ["benchmark_real_agent.py", "reset"])
    assert benchmark.main() == 0
    source = fixture / benchmark.SOURCE
    moved = tmp_path / "moved.py"
    source.rename(moved)
    try:
        source.symlink_to(moved)
    except OSError:
        pytest.skip("symlinks are unavailable")
    assert benchmark.validate() == 1
