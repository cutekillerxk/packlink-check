"""Create a byte-reproducible, zero-install Python zipapp."""

from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def build(output: Path) -> Path:
    output.mkdir(parents=True, exist_ok=True)
    artifact = output / "packlink-check.pyz"
    files = {"__main__.py": b"from packlink_check.cli import main\nraise SystemExit(main())\n"}
    for path in [ROOT / "LICENSE", *sorted((ROOT / "packlink_check").glob("*.py"))]:
        files[path.relative_to(ROOT).as_posix()] = path.read_bytes().replace(b"\r\n", b"\n")
    with zipfile.ZipFile(artifact, "w") as archive:
        for name, body in files.items():
            # Stable metadata, no machine-specific permissions or zlib version dependency.
            item = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            item.create_system = 3
            item.external_attr = 0o100644 << 16
            archive.writestr(item, body)
    digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
    (output / "SHA256SUMS").write_bytes(f"{digest}  {artifact.name}\n".encode("ascii"))
    return artifact


if __name__ == "__main__":
    print(build(ROOT / "dist"))
