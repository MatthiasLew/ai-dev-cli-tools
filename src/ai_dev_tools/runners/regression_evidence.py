"""Validate bounded externally produced before/after pytest XML evidence."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

MAX_BUNDLE_BYTES = 262_144
MAX_XML_BYTES = 98_304
HEX40 = re.compile(r"[0-9a-f]{40}\Z")
HEX64 = re.compile(r"[0-9a-f]{64}\Z")
ASSERTION_MESSAGE = re.compile(r"^(?:AssertionError(?:\b|:)|assert\s)")
ASSERTION_TRACE = re.compile(r"(?m)^E[ \t]+(?:AssertionError\b|assert\s)")


class EvidenceError(ValueError):
    """The supplied artifacts do not meet the paired evidence contract."""


def _unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise EvidenceError("JSON object keys must be unique")
        result[key] = value
    return result


def _object(value: Any, keys: set[str], label: str) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != keys:
        raise EvidenceError(f"{label} requires exactly: {', '.join(sorted(keys))}")
    return value


def _digest(value: Any, pattern: re.Pattern[str], label: str) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise EvidenceError(f"{label} must be a full lowercase hexadecimal digest")
    return value


def _node_label(value: Any, label: str) -> str:
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= 240
        or not value.isprintable()
        or value != value.strip()
    ):
        raise EvidenceError(f"{label} must be a printable test identity of at most 240 characters")
    return value


def _read_bundle(path: Path) -> dict[str, Any]:
    if str(path).startswith(("\\\\", "//")):
        raise EvidenceError("use a local evidence bundle, not a network path")
    try:
        if not path.is_file():
            raise EvidenceError("evidence must be a readable regular file")
        with path.open("rb") as stream:
            raw = stream.read(MAX_BUNDLE_BYTES + 1)
    except OSError as exc:
        raise EvidenceError("could not read evidence bundle") from exc
    if len(raw) > MAX_BUNDLE_BYTES:
        raise EvidenceError(f"evidence exceeds {MAX_BUNDLE_BYTES} bytes")
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs)
    except EvidenceError:
        raise
    except (ValueError, RecursionError) as exc:
        raise EvidenceError("evidence must contain valid UTF-8 JSON") from exc
    return _object(
        data, {"schema_version", "producer", "testcase", "expectation", "before", "after"}, "bundle"
    )


def _outcome(xml: Any, digest: str, classname: str, name: str, phase: str) -> str:
    if not isinstance(xml, str):
        raise EvidenceError(f"{phase}.junit_xml must be a UTF-8 XML string")
    try:
        raw = xml.encode("utf-8")
    except UnicodeError as exc:
        raise EvidenceError(f"{phase}.junit_xml must be a UTF-8 XML string") from exc
    if len(raw) > MAX_XML_BYTES or "<!" in xml:
        raise EvidenceError(f"{phase} XML exceeds limits or contains unsupported declarations")
    if hashlib.sha256(raw).hexdigest() != digest:
        raise EvidenceError(f"{phase} JUnit digest does not match the embedded XML")
    try:
        root = ElementTree.fromstring(raw)
    except ElementTree.ParseError as exc:
        raise EvidenceError(f"{phase} report is not valid JUnit XML") from exc
    cases = list(root.iter("testcase"))
    if root.tag not in {"testsuite", "testsuites"} or len(cases) != 1:
        raise EvidenceError(f"{phase} JUnit must contain exactly one testcase")
    case = cases[0]
    if case.get("classname") != classname or case.get("name") != name:
        raise EvidenceError(f"{phase} JUnit testcase identity does not match the bundle")
    known = {"failure", "error", "skipped", "system-out", "system-err", "properties"}
    if any(child.tag not in known for child in case):
        raise EvidenceError(f"{phase} JUnit contains an unsupported testcase child")
    signals = [child for child in case if child.tag in {"failure", "error", "skipped"}]
    if not signals:
        return "passed"
    if len(signals) != 1 or signals[0].tag != "failure":
        raise EvidenceError(f"{phase} testcase was skipped, errored or has mixed outcomes")
    failure = signals[0]
    failure_type = failure.get("type", "")
    if (
        failure_type not in {"", "AssertionError", "builtins.AssertionError"}
        or not ASSERTION_MESSAGE.match(failure.get("message", ""))
        or not ASSERTION_TRACE.search(failure.text or "")
    ):
        raise EvidenceError(f"{phase} failure does not identify a pytest assertion")
    return "assertion_failed"


def load_regression_evidence(path: Path) -> dict[str, Any]:
    bundle = _read_bundle(path)
    if type(bundle["schema_version"]) is not int or bundle["schema_version"] != 1:
        raise EvidenceError("only evidence schema_version 1 is supported")
    if bundle["producer"] != "pytest-junit":
        raise EvidenceError("only producer pytest-junit is supported")
    node = _object(bundle["testcase"], {"classname", "name"}, "testcase")
    classname = _node_label(node["classname"], "testcase.classname")
    name = _node_label(node["name"], "testcase.name")
    expected = {"before": "assertion_failed", "after": "passed"}
    if bundle["expectation"] != expected:
        raise EvidenceError("expectation must specify before assertion_failed and after passed")

    phases: dict[str, dict[str, str]] = {}
    for phase in ("before", "after"):
        run = _object(
            bundle[phase],
            {"revision", "test_sha256", "contract_sha256", "junit_sha256", "junit_xml"},
            phase,
        )
        revision = _digest(run["revision"], HEX40, f"{phase}.revision")
        digests = {
            key: _digest(run[key], HEX64, f"{phase}.{key}")
            for key in ("test_sha256", "contract_sha256", "junit_sha256")
        }
        outcome = _outcome(run["junit_xml"], digests["junit_sha256"], classname, name, phase)
        if outcome != expected[phase]:
            raise EvidenceError(f"{phase} outcome was {outcome}, expected {expected[phase]}")
        phases[phase] = {"revision": revision, **digests, "outcome": outcome}
    if phases["before"]["revision"] == phases["after"]["revision"]:
        raise EvidenceError("before and after must identify distinct full Git revisions")
    if any(
        phases["before"][key] != phases["after"][key] for key in ("test_sha256", "contract_sha256")
    ):
        raise EvidenceError("before and after must claim identical test and contract digests")

    return {
        "status": "paired_artifacts_match",
        "provenance": "imported_unverified",
        "producer": "pytest-junit",
        "testcase": {"classname": classname, "name": name},
        "expectation": expected,
        **phases,
        "current_worktree_verified": False,
        "notice": (
            "Checked artifact structure and included XML digests only. Producer claims, "
            "historical execution, test strength and current working tree are not verified."
        ),
    }
