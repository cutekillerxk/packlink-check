"""Adapter for GitHub Actions. Invoke with Python's isolated mode (-I)."""

from __future__ import annotations

import os
import secrets
import sys
from pathlib import Path


def run() -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from packlink_check.cli import check, parser, render

    artifact = os.environ.get("PACKLINK_ARTIFACT")
    if not artifact:
        print("Input 'artifact' is required.", file=sys.stderr)
        return 2

    # Equal signs and the '--' marker keep dash-prefixed paths literal.
    options = ["--root=" + os.environ.get("PACKLINK_ROOT", ".")]
    for path in os.environ.get("PACKLINK_REQUIRE", "").splitlines():
        if path.strip():
            options.append("--require=" + path.strip())
    if expected := os.environ.get("PACKLINK_EXPECT"):
        options.append("--expect-links-from=" + expected)
    options.extend(["--", artifact])
    status, report = check(parser().parse_args(options))

    if output := os.environ.get("GITHUB_OUTPUT"):
        with Path(output).open("a", encoding="utf-8") as stream:
            for key in ("status", "issues", "links"):
                if key in report:
                    print(f"{key}={report[key]}", file=stream)

    # Artifact filenames are untrusted. Keep them out of runner command parsing.
    token = secrets.token_hex(24)
    print(f"::stop-commands::{token}")
    try:
        if status == 2:
            print(f"packlink-check: {report['error']!r}")
        else:
            print(render(report))
    finally:
        print(f"::{token}::")
    return status


if __name__ == "__main__":
    raise SystemExit(run())
