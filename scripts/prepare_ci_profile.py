"""Give standalone CI commands a fresh local community telemetry profile."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path


def main() -> int:
    # The runner supplies a temporary directory distinct from HOME and checkout.
    root = Path(os.environ["AI_DEV_CI_PROFILE_ROOT"]).resolve(strict=True)
    profile = Path(tempfile.mkdtemp(prefix="ai-dev-ci-", dir=root))
    variables = {
        "AI_DEV_COMMUNITY_TELEMETRY_CONFIG_DIR": str(profile / "config"),
        "AI_DEV_COMMUNITY_TELEMETRY_DATA_DIR": str(profile / "data"),
        "AI_DEV_COMMUNITY_TELEMETRY_ENDPOINT": "",
    }
    if any("\n" in value or "\r" in value for value in variables.values()):
        raise ValueError("CI profile paths must be single-line")
    # pytest fixtures deliberately override these settings for isolated opt-in
    # tests. A fresh standalone profile uses the normal default OFF behavior.
    with Path(os.environ["GITHUB_ENV"]).open("a", encoding="utf-8", newline="\n") as output:
        for name, value in variables.items():
            output.write(f"{name}={value}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
