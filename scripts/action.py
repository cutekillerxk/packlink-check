"""Adapter for GitHub Actions. Invoke with Python's isolated mode (-I)."""

from __future__ import annotations

import os
import secrets
import sys
from pathlib import Path
from typing import Any


def summary(report: dict[str, Any], fixes: dict[str, str]) -> str:
    """Only counts and known messages belong in the rendered job summary."""
    title = "### Packlink Check"
    if report["status"] == "error":
        return f"{title} · Incomplete\n\nSee the step log for the input or scan error."
    if not report["checked"]:
        return (
            f"{title} · No paths checked\n\n"
            "No symlinks or required paths were found. Set `require` to check your entry point."
        )
    result = "Issues found" if report["issues"] else "All checked paths resolved"
    lines = [
        f"{title} · {result}",
        "",
        "| Entries | Symlinks | Paths checked | Failing paths |",
        "| ---: | ---: | ---: | ---: |",
        f"| {report['entries']} | {report['links']} | {report['checked']} | {report['issues']} |",
    ]
    if report["issues"]:
        lines.append("")
        for code, count in report["by_code"].items():
            if code in fixes:
                lines.append(f"- **{count}** `{code}` — {fixes[code]}")
        lines.extend(["", "See the step log for paths and link targets."])
    return "\n".join(lines)


def run() -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from packlink_check.cli import FIX, check, parser, render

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
    extract = os.environ.get("PACKLINK_EXTRACT_ROOT_ONLY", "false").strip().lower()
    if extract == "true":
        options.append("--extract-root-only")
    options.extend(["--", artifact])
    if extract not in ("false", "true"):
        status = 2
        report = {"status": "error", "error": "extract-root-only must be true or false"}
    else:
        status, report = check(parser().parse_args(options))

    if output := os.environ.get("GITHUB_OUTPUT"):
        with Path(output).open("a", encoding="utf-8") as stream:
            for key in ("status", "issues", "links"):
                if key in report:
                    print(f"{key}={report[key]}", file=stream)

    if destination := os.environ.get("GITHUB_STEP_SUMMARY"):
        try:
            with Path(destination).open("a", encoding="utf-8") as stream:
                print(summary(report, FIX), file=stream)
        except OSError:
            print("Unable to write the optional job summary.", file=sys.stderr)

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
