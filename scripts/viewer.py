"""Build a self-contained viewer from real CLI reports, without network access."""

from __future__ import annotations

import base64
import hashlib
import json
import tarfile
import tempfile
from pathlib import Path

from examples.demo import fixture
from packlink_check import __version__
from packlink_check.cli import FIX, check, parser

ROOT = Path(__file__).resolve().parents[1]


def samples(folder: Path) -> dict:
    """Build fixtures locally and include two verified public release reports."""
    reports = {
        "pnpm": json.loads((ROOT / "viewer/pnpm-11.0.1.json").read_bytes()),
        "pnpm-fixed": json.loads((ROOT / "viewer/pnpm-11.1.0.json").read_bytes()),
    }

    def example(name: str, path: Path, *options: str, expected: int = 1) -> None:
        status, report = check(parser().parse_args([str(path), "--require", "server.js", *options]))
        if status != expected:
            raise ValueError(f"unexpected {name} example status {status}")
        reports[name] = report

    shared = folder / "shared.tgz"
    with tarfile.open(shared, "w:gz") as archive:
        for path in ("server.js", "vendor/Logger/index.js"):
            archive.addfile(tarfile.TarInfo(path))
        for path, target in [
            ("node_modules/common", "../vendor/shared"),
            ("api/common", "../node_modules/common"),
            ("worker/common", "../node_modules/common"),
            ("node_modules/logger", "../vendor/logger"),
        ]:
            member = tarfile.TarInfo(path)
            member.type = tarfile.SYMTYPE
            member.linkname = target
            archive.addfile(member)
    example("shared", shared, "--require", "api/common/index.js")
    example("outside", fixture(folder, "outside"))
    portable = fixture(folder, "portable")
    example("omitted", fixture(folder, "omitted"), "--expect-links-from", str(portable))
    example("portable", portable, expected=0)
    return reports


def digest(value: str) -> str:
    return base64.b64encode(hashlib.sha256(value.encode()).digest()).decode("ascii")


def build(destination: Path) -> Path:
    def load(name: str) -> str:
        return (ROOT / "viewer" / name).read_text(encoding="utf-8")

    with tempfile.TemporaryDirectory() as cache:
        payload = {
            "reports": samples(Path(cache)),
            "targets": json.loads(load("pnpm-targets.json")),
            "fixes": FIX,
            "version": __version__,
        }
    data = json.dumps(payload, sort_keys=True, separators=(",", ":")).replace("<", "\\u003c")
    script = "const DATA=" + data + ";\n" + load("app.js")
    style = load("style.css")
    if "</script" in script.lower() or "</style" in style.lower():
        raise ValueError("Unexpected closing tag in viewer source")
    html = (
        load("index.html")
        .replace("@@SCRIPT_HASH@@", digest(script))
        .replace("@@STYLE_HASH@@", digest(style))
        .replace("@@STYLE@@", style)
        .replace("@@SCRIPT@@", script)
        .replace("@@LICENSE@@", (ROOT / "LICENSE").read_text(encoding="utf-8"))
    )
    destination.mkdir(parents=True, exist_ok=True)
    path = destination / "index.html"
    path.write_bytes(html.encode("utf-8"))
    return path


if __name__ == "__main__":
    print(build(ROOT / "dist" / "site"))
