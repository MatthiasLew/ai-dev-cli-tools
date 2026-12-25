import subprocess
import sys
from pathlib import Path

import pytest

from ai_dev_tools.runners.finish import run_finish


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def _repo(root: Path, effect: str) -> Path:
    (root / ".gitignore").write_text(".ai/\n__pycache__/\n", encoding="utf-8")
    (root / ".ai-dev-tools.toml").write_text(
        '[commands]\ntest = "python verify.py"\n', encoding="utf-8"
    )
    (root / "verify.py").write_text(
        "from pathlib import Path\n"
        'p = Path("app.py")\n'
        'assert p.read_text() == "VALUE = 1\\n"\n'
        'print("1 passed")\n' + effect + "\n",
        encoding="utf-8",
    )
    app = root / "app.py"
    app.write_text("VALUE = 0\n", encoding="utf-8")
    _git(root, "init", "-q")
    _git(root, "add", ".")
    _git(
        root,
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.invalid",
        "commit",
        "-qm",
        "base",
    )
    app.write_text("VALUE = 1\n", encoding="utf-8")
    return app


@pytest.mark.parametrize(
    "effect",
    [
        'p.write_text("VALUE = 2\\n")',
        'Path("untracked.py").write_text("VALUE = 2\\n")',
        'import os\ns = p.stat()\np.write_text("VALUE = 2\\n")\n'
        'os.utime(p, ns=(s.st_atime_ns, s.st_mtime_ns))',
        'import subprocess\nsubprocess.run(["git", "-c", "user.name=Test", "-c", '
        '"user.email=test@example.invalid", "commit", "--allow-empty", "-qm", "next"], '
        'check=True)',
    ],
)
def test_finish_rejects_changed_validation_snapshot(tmp_path: Path, effect: str) -> None:
    _repo(tmp_path, effect)
    report = run_finish(tmp_path)
    assert report.summary["validation"]["checks"] == "success"
    assert report.summary["ready_to_commit"] is False
    assert "VALIDATION_SNAPSHOT_CHANGED" in report.summary["blocking_reason_codes"]
    assert report.summary["validation"]["freshness"]["status"] == "changed"


def test_finish_accepts_unchanged_snapshot_and_generated_reports(tmp_path: Path) -> None:
    _repo(
        tmp_path,
        'Path(".ai").mkdir(exist_ok=True)\nPath(".ai/synthetic.txt").write_text("generated")',
    )
    report = run_finish(tmp_path)
    assert report.summary["ready_to_commit"] is True
    freshness = report.summary["validation"]["freshness"]
    assert freshness["status"] == "matching"
    assert freshness["before"] == freshness["after"]
    assert len(freshness["before"]) == 64
    assert freshness["mode"] == "changed"


def test_finish_snapshot_change_preserves_real_test_result(tmp_path: Path) -> None:
    app = _repo(tmp_path, 'p.write_text("VALUE = 2\\n")')
    report = run_finish(tmp_path)
    assert report.summary["ready_to_commit"] is False
    assert app.read_text() == "VALUE = 2\n"
    second = subprocess.run([sys.executable, "verify.py"], cwd=tmp_path, capture_output=True)
    assert second.returncode != 0


def test_finish_does_not_reuse_a_cached_green_check(tmp_path: Path) -> None:
    from ai_dev_tools.runners.check import run_check

    _repo(
        tmp_path,
        'counter = Path(".ai/count.txt")\n'
        'counter.write_text(str(int(counter.read_text()) + 1) if counter.exists() else "1")',
    )
    assert run_check(tmp_path, mode="changed").status == "success"
    assert run_check(tmp_path, mode="changed").summary["execution"]["cache_hits"] == 1
    assert (tmp_path / ".ai/count.txt").read_text() == "1"
    report = run_finish(tmp_path)
    assert report.summary["ready_to_commit"] is True
    assert report.summary["validation"]["freshness"]["cache_enabled"] is False
    assert (tmp_path / ".ai/count.txt").read_text() == "2"


def test_finish_blocks_when_snapshot_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from ai_dev_tools.runners import finish

    _repo(tmp_path, "pass")
    monkeypatch.setattr(finish, "capture_indexed_input_fingerprint", lambda root: None)
    report = run_finish(tmp_path)
    assert report.summary["validation"]["checks"] == "success"
    assert report.summary["ready_to_commit"] is False
    assert report.summary["validation"]["freshness"]["status"] == "unverified"
    assert "VALIDATION_SNAPSHOT_UNVERIFIED" in report.summary["blocking_reason_codes"]


def test_fingerprint_cannot_silently_omit_unreadable_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from ai_dev_tools.cache.repository import capture_indexed_input_fingerprint

    app = _repo(tmp_path, "pass")
    original = Path.stat

    def fake_stat(path: Path, *, follow_symlinks: bool = True):  # type: ignore[no-untyped-def]
        if path == app:
            raise PermissionError("synthetic inaccessible source")
        return original(path, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(Path, "stat", fake_stat)
    assert capture_indexed_input_fingerprint(tmp_path) is None
