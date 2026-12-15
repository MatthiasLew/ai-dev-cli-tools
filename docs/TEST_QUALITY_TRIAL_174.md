# NEW-003: first regression-quality trial (AI Dev #174)

On Lenovo, Python 3.13.15 and ai-dev 1.3.1, the identical test distinguished the parent from the fix.

| Tracked source revision | Result | Probe exit | Wall time |
| --- | --- | ---: | ---: |
| `f3134429a5d08eccceb69ae419aeb5c2eb816df0` (parent) | Expected FAIL: uncaught `FileExistsError` (errno 17) from writing the report; the exception names the fixture's blocked destination | 1 | 0.759 s |
| `880050eab8f0421ae57592e0baa12e5592fb7ac6` (#174) | PASS: CLI returned 1 and valid JSON with `environment_error` and `CHECK_REPORT_WRITE_FAILED`, no traceback | 0 | 1.037 s |

## Reproduce

For each revision, run the following PowerShell commands in the repository. Use a fresh, writable temporary directory for `$scratch`, and write the probe below to `$probe` in that directory. Set `$label` to `before` or `after`, and `$rev` to the corresponding full SHA above.

```powershell
$env:AI_DEV_COMMUNITY_TELEMETRY_NO_AUTO_FLUSH = '1'
$env:AI_DEV_COMMUNITY_TELEMETRY_CONFIG_DIR = $scratch
$env:AI_DEV_COMMUNITY_TELEMETRY_DATA_DIR = $scratch
$zip = Join-Path $scratch "$label.zip"
$source = Join-Path $scratch $label
git archive --format=zip -o $zip $rev src
Expand-Archive -LiteralPath $zip -DestinationPath $source
python -I -B $probe (Join-Path $source 'src') (Join-Path $scratch "$label-fixture")
```

```python
import contextlib
import io
import json
import sys
import traceback
from pathlib import Path

src, fixture = map(Path, sys.argv[1:3])
sys.path.insert(0, str(src))
from ai_dev_tools.cli import main
from ai_dev_tools import __version__
from ai_dev_tools.runners import check
assert Path(check.__file__).resolve().is_relative_to(src.resolve())

fixture.mkdir()
(fixture / "blocked").write_text("regular file", encoding="utf-8")
(fixture / ".ai-dev-tools.toml").write_text(
    "[commands]\ntest='unused-synthetic-command'\n[reports]\ndirectory='blocked'\n",
    encoding="utf-8",
)
args = ["--project", str(fixture), "--json", "check", "--mode", "fast", "--explain"]
out, err = io.StringIO(), io.StringIO()
try:
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(args)
except OSError as exc:
    if str(exc.filename) == str(fixture / "blocked") and exc.errno in {13, 17} and any(
        f.name == "_write_check_reports" for f in traceback.extract_tb(exc.__traceback__)
    ):
        print(f"FAIL_EXPECTED ai-dev={__version__} uncaught={type(exc).__name__} errno={exc.errno}")
        sys.exit(1)
    raise
payload = json.loads(out.getvalue())
assert code == 1 and payload["status"] == "environment_error"
assert payload["summary"]["reason_code"] == "CHECK_REPORT_WRITE_FAILED"
assert payload["summary"]["explain_only"] is True
assert any("[reports].directory" in issue["message"] for issue in payload["issues"])
assert "Traceback" not in err.getvalue() + out.getvalue()
print(f"PASS ai-dev={__version__} cli_exit={code} reason={payload['summary']['reason_code']}")
```

The probe invokes the actual CLI entry function rather than simulating the planner. The fixture uses a regular file where a report directory is expected; it does not rely on Windows ACLs, administrator access or any existing user's files. The check is explain-only, so the synthetic child command is not run. The probe treats only this verified write-path exception as the intended pre-fix failure. No runtime patching, telemetry uploads, or provider calls were used.

This is one real historical regression, not a general test-quality score. It does not evaluate mutation breadth or provider token savings. Wall times are single observations, not a performance comparison.
