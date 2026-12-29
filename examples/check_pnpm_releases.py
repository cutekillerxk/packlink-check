"""Verify the two pinned Linux x64 archives used in the viewer.

See docs/releases.md. Never extract the tarballs or execute their contents.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import posixpath
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PREFIX = "dist/node_modules/.bin/"
DIGESTS = {
    "11.0.1": "8094c4cea89440c2a4208f5a6402de7b3802bb39c480c1d854519b0545c1554d",
    "11.1.0": "f8da71d8f9440b31d3a62edb2d910e7c4148b32767d8f203a514db82ea7dbe5f",
}


def check_digest(path: Path, version: str) -> None:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    if digest.hexdigest() != DIGESTS[version]:
        raise SystemExit(f"Expected the {version} pnpm-linux-x64.tar.gz release asset.")


def scan(path: Path, exit_code: int, reference: Path | None = None) -> dict:
    command = [sys.executable, "-m", "packlink_check", str(path), "--json"]
    if reference is not None:
        command.extend(["--expect-links-from", str(reference)])
    result = subprocess.run(command, cwd=ROOT, capture_output=True, timeout=120, check=False)
    if result.returncode != exit_code:
        raise RuntimeError(f"Unexpected CLI exit {result.returncode} for {path.name}")
    return json.loads(result.stdout)


def headers(path: Path) -> tuple[dict[str, str], set[str]]:
    """Only for these exact archives, whose fixed links each take a single hop."""
    links = {}
    files = set()
    with tarfile.open(path, "r|gz") as archive:
        for item in archive:
            name = posixpath.normpath(item.name)
            if item.issym():
                links[name] = item.linkname
            elif item.isfile():
                files.add(name)
    return links, files


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("old", type=Path, help="v11.0.1 Linux x64 tarball")
    parser.add_argument("new", type=Path, help="v11.1.0 Linux x64 tarball")
    args = parser.parse_args()
    if not __debug__:
        parser.error("Run with assertions enabled.")
    old, new = args.old.resolve(), args.new.resolve()
    check_digest(old, "11.0.1")
    check_digest(new, "11.1.0")

    for version, path, status in [("11.0.1", old, 1), ("11.1.0", new, 0)]:
        expected = json.loads((ROOT / "viewer" / f"pnpm-{version}.json").read_bytes())
        report = scan(path, status)
        assert report == expected, f"Report differs for {version}"
        print(version, report["entries"], "entries,", report["issues"], "issues, exit", status)

    combined = scan(new, 0, reference=old)
    assert combined["source_links"] == combined["checked"] == 4
    assert combined["issues"] == 0

    before, _ = headers(old)
    after, files = headers(new)
    targets = json.loads((ROOT / "viewer/pnpm-targets.json").read_bytes())
    assert len(before) == len(after) == 4
    assert all(posixpath.isabs(value) for value in before.values())
    assert before.keys() == after.keys()
    assert after == {PREFIX + path: target for path, target in targets.items()}
    for name, value in after.items():
        assert not posixpath.isabs(value)
        target = posixpath.normpath(posixpath.join(posixpath.dirname(name), value))
        assert target in files
    print("All four symlink names survived. Each new relative target is a regular file.")


if __name__ == "__main__":
    main()
