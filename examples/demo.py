"""Run a broken, fixed and omitted-link example without native symlink privileges."""

from __future__ import annotations

import argparse
import io
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def fixture(folder: Path, state: str) -> Path:
    path = folder / f"{state}.tgz"
    with tarfile.open(path, "w:gz") as archive:
        for name in ["server.js", "vendor/lib/index.js"]:
            body = b"module.exports = 'sample';\n"
            item = tarfile.TarInfo(name)
            item.size = len(body)
            archive.addfile(item, io.BytesIO(body))
        if state != "omitted":
            item = tarfile.TarInfo("node_modules/@demo/lib")
            item.type = tarfile.SYMTYPE
            item.linkname = "../../../packages/lib" if state == "outside" else "../../vendor/lib"
            archive.addfile(item)
    return path


def demo(folder: Path) -> None:
    for state, expected in [("outside", 1), ("portable", 0), ("omitted", 1)]:
        path = fixture(folder, state)
        args = ["--require", "server.js"]
        if state == "omitted":
            args += ["--expect-links-from", str(folder / "portable.tgz")]
        print(f"\n--- {path.name} (expected exit {expected}) ---", flush=True)
        result = subprocess.run(
            [sys.executable, "-m", "packlink_check", str(path), *args],
            cwd=ROOT,
            check=False,
        )
        if result.returncode != expected:
            raise SystemExit(f"unexpected exit {result.returncode} for {state}")
    print("\nAll three example outcomes matched.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="keep the archives in a new directory")
    args = parser.parse_args()
    if args.out:
        args.out.mkdir(parents=True)
        demo(args.out.absolute())
    else:
        with tempfile.TemporaryDirectory() as temporary:
            demo(Path(temporary))
