"""Command line and stable, machine-readable reports."""

from __future__ import annotations

import argparse
import json
import sys
import tarfile
import zipfile
import zlib
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from typing import Any

from . import __version__
from .inputs import Limits, scan
from .model import InputError, relative_name, resolve

FIX = {
    "absolute": "Package the target and recreate the link relative to its containing directory.",
    "backslash": "Write relative archive links with '/' separators for POSIX deployments.",
    "outside": "Include the target inside the artifact, then relink to that internal copy.",
    "hardlink-outside": "Unpack the full tar first or store this file inside the selected subtree.",
    "cycle": "Break the loop by pointing one link at a real file or directory.",
    "missing": "Include the missing path during packaging or correct the path that references it.",
    "case-mismatch": "Match the exact capitalization used by the packaged entry.",
    "not-directory": "Use a directory here or correct the path and its trailing slash.",
    "hop-limit": "Shorten this chain to at most 40 link expansions.",
    "path-limit": "Shorten the expanded target path or reduce directory nesting.",
}


def _positive(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return number


def parser() -> argparse.ArgumentParser:
    defaults = Limits()
    result = argparse.ArgumentParser(
        prog="packlink-check",
        description="Check whether deployment links survive moving an isolated artifact.",
        allow_abbrev=False,
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    result.add_argument(
        "artifact", type=Path, help="directory, ZIP, tar, .tgz, .tar.gz or .tar.bz2"
    )
    result.add_argument("--root", default=".", metavar="DIR", help="deploy only this subtree")
    result.add_argument(
        "--extract-root-only",
        action="store_true",
        help="check tar hard links as if only the selected --root were extracted",
    )
    result.add_argument(
        "--require",
        action="append",
        default=[],
        metavar="PATH",
        help="require a path inside the deployed root, ending in / for a directory (repeatable)",
    )
    result.add_argument(
        "--expect-links-from",
        type=Path,
        metavar="SOURCE",
        help="require every symlink path from SOURCE to still resolve in the artifact",
    )
    result.add_argument("--json", action="store_true", help="emit one JSON report on stdout")
    result.add_argument(
        "--limit",
        type=_positive,
        default=20,
        metavar="N",
        help="show at most N findings, counting all failures",
    )
    result.add_argument(
        "--max-entries",
        type=_positive,
        default=defaults.entries,
        metavar="N",
        help="stop after N entries per input, including implicit directories",
    )
    result.add_argument(
        "--max-tar-mib",
        type=_positive,
        default=defaults.tar_mib,
        metavar="N",
        help="limit each uncompressed tar scan to N MiB",
    )
    result.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return result


def inspect_artifact(args: argparse.Namespace) -> dict[str, Any]:
    limits = Limits(entries=args.max_entries, tar_mib=args.max_tar_mib)
    required = {relative_name(value) for value in args.require}
    directories = {relative_name(value) for value in args.require if value.endswith(("/", "/."))}
    expected: set[str] = set()
    if args.expect_links_from is not None:
        expected = set(scan(args.expect_links_from, limits).tree.links())
    snapshot = scan(
        args.artifact,
        limits,
        extract_root=args.root if args.extract_root_only else None,
    )
    tree = snapshot.tree.subtree(args.root)
    links = set(tree.links())
    checks = {"link": links, "required": required, "source-link": expected}
    hard_links: set[str] = set()
    if args.extract_root_only and snapshot.kind.startswith("tar"):
        hard_links = {name for name, node in tree.entries.items() if node.kind == "tar-hard-link"}
    if hard_links:
        checks["tar-hard-link"] = hard_links
    paths = sorted(links | required | expected | hard_links)
    failures: Counter[str] = Counter()
    findings: list[dict[str, Any]] = []
    for name in paths:
        issue = resolve(tree, name, directory=name in directories)
        if issue is None:
            continue
        failures[issue.code] += 1
        if len(findings) < args.limit:
            finding = asdict(issue)
            finding["checks"] = [key for key, names in checks.items() if name in names]
            finding["fix"] = FIX[issue.code]
            findings.append(finding)
    return {
        "schema": 1,
        "status": "issues" if failures else "ok",
        "input": snapshot.kind,
        "entries": len(tree.entries) - 1,
        "links": len(links),
        **({"tar_hard_links": len(hard_links)} if hard_links else {}),
        "required": len(required),
        "source_links": len(expected),
        "checked": len(paths),
        "issues": failures.total(),
        "by_code": dict(sorted(failures.items())),
        "omitted": failures.total() - len(findings),
        "findings": findings,
    }


def render(report: dict[str, Any]) -> str:
    def count(key: str, unit: str, plural: str | None = None) -> str:
        n = report[key]
        return f"{n} {unit if n == 1 else plural or unit + 's'}"

    status = "FAIL" if report["issues"] else "OK"
    counts = [count("entries", "entry", "entries"), count("links", "symlink")]
    if report.get("tar_hard_links"):
        counts.append(count("tar_hard_links", "tar hard link"))
    counts.extend([count("checked", "path") + " checked", count("issues", "issue")])
    lines = [f"{status}  {report['input']}  " + ", ".join(counts)]
    tips: dict[str, str] = {}
    for item in report["findings"]:
        code = item["code"]
        checks = ", ".join(item["checks"])
        lines.append(f"\n[{code}] {item['path']!r} ({checks})")
        for step in item["chain"]:
            lines.append(f"  {step['path']!r} -> {step['target']!r}")
        if code == "hardlink-outside":
            lines.append(f"  needs archive member {item['at']!r} outside the selected root")
        elif item["at"] != item["path"] or not item["chain"]:
            lines.append(f"  stopped at {item['at']!r}")
        if item["suggestion"]:
            lines.append(f"  packaged spelling: {item['suggestion']!r}")
        tips[code] = item["fix"]
    if report["omitted"]:
        lines.append(f"\n{report['omitted']} more issues. Increase --limit to show more.")
    if tips:
        lines.append("\nHow to fix")
        lines.extend(f"  [{code}] {tip}" for code, tip in tips.items())
    elif not report["checked"]:
        lines.append("No links or required paths to check. Use --require to verify an entry point.")
    return "\n".join(lines)


def check(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    try:
        report = inspect_artifact(args)
    except (
        InputError,
        OSError,
        EOFError,
        ValueError,
        OverflowError,
        RuntimeError,
        tarfile.TarError,
        zipfile.BadZipFile,
        zlib.error,
    ) as exc:
        error = str(exc) or type(exc).__name__
        return 2, {"schema": 1, "status": "error", "error": error}
    return (1 if report["issues"] else 0), report


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    status, report = check(args)
    if args.json:
        print(json.dumps(report, indent=2))
    elif status == 2:
        print(f"packlink-check: {report['error']!r}", file=sys.stderr)
    else:
        text = render(report)
        try:
            print(text)
        except UnicodeEncodeError:
            # Windows pipes can use a legacy code page that cannot encode an entry.
            print(text.encode("ascii", "backslashreplace").decode("ascii"))
    return status
