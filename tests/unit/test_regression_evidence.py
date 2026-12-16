import hashlib
import json
from pathlib import Path
from typing import Any, NoReturn

import pytest

from ai_dev_tools.cli import main
from ai_dev_tools.runners.regression_evidence import EvidenceError, load_regression_evidence

BEFORE = '<failure message="assert False">E   assert False</failure>'


def _bundle(before: str = BEFORE, after: str = "") -> dict[str, Any]:
    def phase(revision: str, outcome: str) -> dict[str, Any]:
        xml = (
            '<testsuite><testcase classname="test_app" name="test_x">'
            f"{outcome}</testcase></testsuite>"
        )
        return {
            "revision": revision * 40,
            "test_sha256": "c" * 64,
            "contract_sha256": "d" * 64,
            "junit_sha256": hashlib.sha256(xml.encode()).hexdigest(),
            "junit_xml": xml,
        }

    return {
        "schema_version": 1,
        "producer": "pytest-junit",
        "testcase": {"classname": "test_app", "name": "test_x"},
        "expectation": {"before": "assertion_failed", "after": "passed"},
        "before": phase("a", before),
        "after": phase("b", after),
    }


def _write(tmp_path: Path, data: dict[str, Any]) -> Path:
    path = tmp_path / "evidence.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_regression_evidence_is_imported_only(tmp_path: Path) -> None:
    result = load_regression_evidence(_write(tmp_path, _bundle()))
    assert result["provenance"] == "imported_unverified"
    assert result["current_worktree_verified"] is False
    assert result["before"]["outcome"] == "assertion_failed"
    assert result["after"]["outcome"] == "passed"
    assert "junit_xml" not in result["before"]


@pytest.mark.parametrize(
    ("before", "after", "message"),
    [
        ("", "", "expected assertion_failed"),
        ("<skipped/>", "", "skipped"),
        ("<error/>", "", "errored"),
        ('<failure message="failed">E   RuntimeError: setup</failure>', "", "pytest assertion"),
        (BEFORE, BEFORE, "expected passed"),
        (BEFORE, "<unknown/>", "unsupported"),
        ('<!DOCTYPE suite><failure message="assert False"/>', "", "declarations"),
    ],
)
def test_rejects_nonqualifying_outcomes(
    tmp_path: Path, before: str, after: str, message: str
) -> None:
    with pytest.raises(EvidenceError, match=message):
        load_regression_evidence(_write(tmp_path, _bundle(before, after)))


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("revision", "a" * 40, "distinct"),
        ("revision", "abcd", "full lowercase"),
        ("test_sha256", "e" * 64, "identical test"),
        ("contract_sha256", "f" * 64, "identical test"),
        ("junit_sha256", "e" * 64, "digest does not match"),
    ],
)
def test_binds_revision_and_artifact_claims(
    tmp_path: Path, field: str, value: str, message: str
) -> None:
    data = _bundle()
    data["after"][field] = value
    with pytest.raises(EvidenceError, match=message):
        load_regression_evidence(_write(tmp_path, data))


def test_rejects_other_testcase(tmp_path: Path) -> None:
    data = _bundle()
    data["testcase"]["name"] = "test_other"
    with pytest.raises(EvidenceError, match="identity"):
        load_regression_evidence(_write(tmp_path, data))


def test_cli_rejects_bad_evidence_before_running_finish(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from ai_dev_tools.runners import finish

    def unexpected_finish(*args: object, **kwargs: object) -> NoReturn:
        pytest.fail("invalid evidence must be rejected before project checks")

    monkeypatch.setattr(finish, "run_finish", unexpected_finish)
    path = _write(tmp_path, _bundle(before=""))
    assert main(["--json", "finish", "--regression-evidence", str(path)]) == 2
    assert json.loads(capsys.readouterr().out)["status"] == "invalid_regression_evidence"
