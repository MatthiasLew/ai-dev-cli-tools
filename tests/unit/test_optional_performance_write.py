"""Optional timing persistence must not discard the command result."""

import io
import json
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_dev_tools.cli import main
from ai_dev_tools.models.report import Issue, Report, Status


class OptionalPerformanceWriteTests(TestCase):
    def assert_preserved_status(self, status: Status, expected_code: int) -> None:
        with TemporaryDirectory() as folder:
            original = Report("check", Path(folder), status=status)
            original.summary["result"] = "fixture-result"
            original.issues.append(Issue("info", "Fixture issue", code="FIXTURE"))
            output = io.StringIO()
            # This is a CLI/report-boundary test: dispatch is synthetic and
            # telemetry is replaced entirely, not exercised.
            with (
                patch("ai_dev_tools.cli._dispatch", return_value=original),
                patch("ai_dev_tools.community.start_background_autoflush"),
                patch("ai_dev_tools.community.record_command_event"),
                patch("ai_dev_tools.community.wait_for_autoflush"),
                patch(
                    "ai_dev_tools.runners.performance.record_performance",
                    side_effect=PermissionError("fixture"),
                ) as writer,
                redirect_stdout(output),
            ):
                code = main(["--project", folder, "--json", "check", "--explain"])
            writer.assert_called_once()
            self.assertEqual(code, expected_code)
            payload = json.loads(output.getvalue())
            self.assertEqual(payload["status"], status)
            self.assertEqual(payload["exit_code"], expected_code)
            self.assertEqual(payload["summary"]["result"], "fixture-result")
            self.assertEqual(
                [issue["code"] for issue in payload["issues"]],
                ["FIXTURE", "PERFORMANCE_RECORD_UNAVAILABLE"],
            )

    def test_successful_check_is_preserved(self) -> None:
        self.assert_preserved_status("success", 0)

    def test_failed_check_is_preserved(self) -> None:
        self.assert_preserved_status("failed", 1)

    def test_real_explain_plan_survives_optional_write_failure(self) -> None:
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "pyproject.toml").write_text(
                '[project]\nname="fixture"\nversion="1.0"\n', encoding="utf-8"
            )
            (root / ".ai-dev-tools.toml").write_text(
                '[commands]\ntest="python -m pytest -q"\n', encoding="utf-8"
            )
            tests = root / "tests"
            tests.mkdir()
            (tests / "test_fixture.py").write_text(
                "def test_fixture():\n    assert 1 + 1 == 2\n", encoding="utf-8"
            )
            args = ["--project", folder, "--json", "check", "--mode", "full",
                    "--no-cache", "--explain"]
            normal = io.StringIO()
            failed_write = io.StringIO()
            # The actual planner operates on a synthetic repository. No project
            # command runs in explain mode; the community transport is mocked.
            with patch("ai_dev_tools.community.service.send_event") as send:
                with redirect_stdout(normal):
                    self.assertEqual(main(args), 0)
                with (
                    patch("ai_dev_tools.runners.performance.record_performance",
                          side_effect=PermissionError("fixture")) as writer,
                    redirect_stdout(failed_write),
                ):
                    self.assertEqual(main(args), 0)
                send.assert_not_called()
            writer.assert_called_once()
            before = json.loads(normal.getvalue())
            after = json.loads(failed_write.getvalue())
            self.assertTrue(before["summary"]["plan"])
            self.assertTrue(after["summary"]["explain_only"])
            self.assertEqual(after["summary"]["plan"], before["summary"]["plan"])
            self.assertEqual(after["summary"]["selected_checks"],
                             before["summary"]["selected_checks"])
            self.assertEqual(after["status"], before["status"])
            self.assertEqual(after["exit_code"], before["exit_code"])
            self.assertIn("PERFORMANCE_RECORD_UNAVAILABLE",
                          [issue["code"] for issue in after["issues"]])
