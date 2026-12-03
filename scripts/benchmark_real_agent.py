"""Run a user-configured agent driver against a disposable pricing fixture."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / ".ai" / "tmp" / "real-agent-repair"
SOURCE = Path("src/pricing.py")
REFERENCE = ROOT / "examples" / "benchmarks" / "fixtures" / "agent-workflow" / SOURCE
MARKER = "ai-dev real agent fixture v1\n"
PROJECT = Path("pyproject.toml")
MARKER_FILE = Path(".fixture-marker")
PROMPT = (
    "Correct calculate_total so it adds the normalized subtotal and tax. "
    "Preserve normalization and preserve unrelated behavior. Edit only src/pricing.py."
)
ORACLE = """\
import runpy
module = runpy.run_path('src/pricing.py')
total = module['calculate_total']
for subtotal, tax, expected in ((1000, 230, 1230), (-10, 20, 20), (30, -5, 30), (0, 0, 0)):
    assert total(subtotal, tax) == expected, (subtotal, tax, expected)
assert module['format_total'](1230) == '12.30'
for index in range(1, 81):
    assert module[f'stable_pricing_helper_{index}'](10) == 10 + index
"""


def fixture_files() -> dict[Path, bytes]:
    source = REFERENCE.read_text(encoding="utf-8").replace(
        "return subtotal + tax", "return subtotal - tax", 1
    )
    return {
        SOURCE: source.encode("utf-8"),
        MARKER_FILE: MARKER.encode("utf-8"),
        PROJECT: b'[project]\nname = "pricing-fixture"\nversion = "0"\n',
    }


def fixture_matches(*, repaired: bool) -> bool:
    if FIXTURE.resolve() != FIXTURE or not FIXTURE.is_dir():
        return False
    files = fixture_files()
    # The directory inventory also rejects empty directories, links, and non-regular files.
    if {path.relative_to(FIXTURE) for path in FIXTURE.iterdir()} != {
        SOURCE.parent,
        MARKER_FILE,
        PROJECT,
    } or not stat.S_ISDIR((FIXTURE / SOURCE.parent).lstat().st_mode):
        return False
    if {path.name for path in (FIXTURE / SOURCE.parent).iterdir()} != {SOURCE.name}:
        return False
    for path, original in files.items():
        current = FIXTURE / path
        if not stat.S_ISREG(current.lstat().st_mode):
            return False
        should_change = repaired and path == SOURCE
        if (current.read_bytes() != original) != should_change:
            return False
    return True


def validate() -> int:
    if not fixture_matches(repaired=True):
        print("First-final fixture failed the file inventory check.", file=sys.stderr)
        return 1
    oracle = subprocess.run(
        [sys.executable, "-I", "-S", "-B", "-c", ORACLE],
        cwd=FIXTURE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if oracle.returncode != 0:
        print("First-final pricing behavior failed validation.", file=sys.stderr)
        return 1
    print("Verified pricing and normalization")
    return 0


def run_trial(variant: str) -> int:
    if not fixture_matches(repaired=False):
        print("Trial did not start from the clean, unrepaired fixture.", file=sys.stderr)
        return 1
    config = Path(os.environ["AI_DEV_BENCHMARK_AGENT_CONFIG"]).read_text(encoding="utf-8")
    argv = json.loads(config)[variant]
    if not isinstance(argv, list) or not argv or not all(isinstance(arg, str) for arg in argv):
        raise ValueError(f"Configure {variant} as a non-empty JSON array of strings")
    env = {
        **os.environ,
        "AI_DEV_BENCHMARK_VARIANT": variant,
        "AI_DEV_BENCHMARK_PROMPT": PROMPT,
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    return subprocess.run(argv, cwd=FIXTURE, env=env, check=False).returncode


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("reset", "baseline", "ai-dev", "validate"))
    action = parser.parse_args().action
    if action == "reset":
        if FIXTURE.resolve() != FIXTURE or (FIXTURE.exists() and not FIXTURE.is_dir()):
            raise ValueError(f"Unexpected fixture path: {FIXTURE}")
        marker = FIXTURE / MARKER_FILE
        if FIXTURE.exists():
            if not marker.is_file() or marker.read_text(encoding="utf-8") != MARKER:
                raise ValueError(f"Refusing to replace unrecognized fixture directory: {FIXTURE}")
            shutil.rmtree(FIXTURE)
        (FIXTURE / SOURCE).parent.mkdir(parents=True, exist_ok=True)
        for path, content in fixture_files().items():
            (FIXTURE / path).write_bytes(content)
        return 0
    if action == "validate":
        return validate()
    return run_trial(action)


if __name__ == "__main__":
    raise SystemExit(main())
