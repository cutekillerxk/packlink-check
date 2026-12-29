"""Build both standalone release files and a shared checksum manifest."""

from __future__ import annotations

import hashlib
from pathlib import Path

from scripts.build import ROOT
from scripts.build import build as build_cli
from scripts.viewer import build as build_viewer


def release(output: Path) -> Path:
    cli = build_cli(output)
    site = build_viewer(output / "site")
    viewer = output / "packlink-check.html"
    viewer.write_bytes(site.read_bytes())
    checksums = output / "SHA256SUMS"
    lines = (
        f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n" for path in (cli, viewer)
    )
    checksums.write_bytes("".join(lines).encode("ascii"))
    return checksums


if __name__ == "__main__":
    print(release(ROOT / "dist"))
