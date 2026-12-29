"""Reproduce a deployment failure with a real, registry-free pnpm 10 workspace."""

from __future__ import annotations

import argparse
import json
import os
import stat
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = "@packlink-lab/app"
LIB = "@packlink-lab/lib"


def package(path: Path, **fields) -> None:
    path.mkdir(parents=True)
    manifest = {"private": True, "version": "1.0.0", **fields}
    (path / "package.json").write_text(json.dumps(manifest), encoding="utf8")


def make_zip(stage: Path, destination: Path) -> None:
    """Write the equivalent of a Unix zip -y, including links to directories."""
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
        for folder, dirs, files in os.walk(stage, followlinks=False):
            for child in sorted(dirs + files):
                source = Path(folder) / child
                name = "app/" + source.relative_to(stage).as_posix()
                if source.is_symlink():
                    item = zipfile.ZipInfo(name)
                    item.create_system = 3
                    item.external_attr = (stat.S_IFLNK | 0o777) << 16
                    archive.writestr(item, os.readlink(source).encode("utf8"))
                else:
                    archive.write(source, name)


def lab(folder: Path, pnpm: list[str]) -> None:
    home = folder / "home"
    home.mkdir()
    env = dict(
        os.environ,
        HOME=str(home),
        XDG_CACHE_HOME=str(home / ".cache"),
        XDG_DATA_HOME=str(home / ".local/share"),
        XDG_CONFIG_HOME=str(home / ".config"),
        NO_UPDATE_NOTIFIER="1",
        COREPACK_ENABLE_NETWORK="0",
        npm_config_offline="true",
        npm_config_ignore_scripts="true",
        npm_config_store_dir=str(home / "store"),
        npm_config_userconfig=str(home / ".npmrc"),
        CI="true",
    )
    for key in ("NODE_OPTIONS", "NODE_PATH"):
        env.pop(key, None)

    def run(*args, cwd=folder, code=0):
        result = subprocess.run(
            args,
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=90,
        )
        if result.returncode != code:
            raise RuntimeError(
                f"Expected exit {code} from {args}.\n{result.stdout}\n{result.stderr}"
            )
        return result

    version = run(*pnpm, "--version").stdout.strip()
    print(f"Node {run('node', '--version').stdout.strip()} · pnpm {version}")
    workspace = folder / "checkout"
    app = workspace / "packages/app"
    lib = workspace / "packages/lib"
    package(workspace, name="packlink-lab")
    package(app, name=APP, dependencies={LIB: "workspace:*"})
    package(lib, name=LIB, main="index.js")
    (workspace / "pnpm-workspace.yaml").write_text(
        "packages:\n  - 'packages/*'\nhoistWorkspacePackages: false\n", encoding="utf8"
    )
    (lib / "index.js").write_text("module.exports = 'local-only';\n", encoding="utf8")
    (app / "server.js").write_text(f"console.log(require('{LIB}'));\n", encoding="utf8")

    run(*pnpm, "install", "--offline", "--ignore-scripts", "--no-frozen-lockfile", cwd=workspace)
    portable = folder / "deployed"
    run(*pnpm, "--filter", APP, "--prod", "deploy", "--legacy", portable, cwd=workspace)
    hoisted = folder / "hoisted"
    run(
        *pnpm,
        "--config.hoist-workspace-packages=true",
        "--filter",
        APP,
        "--prod",
        "deploy",
        "--legacy",
        hoisted,
        cwd=workspace,
    )

    def node(stage, works):
        result = run("node", "server.js", cwd=stage, code=0 if works else 1)
        if works and result.stdout.strip() != "local-only":
            raise RuntimeError("Node did not load the expected package")
        if not works and "MODULE_NOT_FOUND" not in result.stderr:
            raise RuntimeError(f"Unexpected failure: {result.stderr}")

    cases = [
        # name, directory, all links portable, Node entry point works in isolation
        ("direct", app, False, False),
        ("hoisted", hoisted, False, True),
        ("deployed", portable, True, True),
    ]
    for name, stage, good, usable in cases:
        node(stage, True)
        tarball = folder / f"{name}.tgz"
        zipped = folder / f"{name}.zip"
        run("tar", "-czf", tarball, "-C", stage, ".")
        make_zip(stage, zipped)
        for source in (stage, tarball, zipped):
            cmd = [
                sys.executable,
                "-m",
                "packlink_check",
                source,
                "--json",
                "--require",
                "server.js",
            ]
            if source == zipped:
                cmd.extend(["--root", "app"])
            result = run(*cmd, cwd=ROOT, code=0 if good else 1)
            report = json.loads(result.stdout)
            if not good and report["by_code"] != {"outside": 1}:
                raise RuntimeError(result.stdout)
            if not report["links"]:
                raise RuntimeError("Expected a real workspace link")
            print(f"{name:10} {report['input']:10} {report['links']} links  {report['by_code']}")

        # Extract only the archive generated above from our own two-package workspace.
        isolated = folder / "empty-machine" / name
        isolated.mkdir(parents=True)
        run("tar", "-xzf", tarball, "-C", isolated)
        node(isolated, usable)
        print(f"{name:10} Node after unpacking: {'works' if usable else 'MODULE_NOT_FOUND'}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="keep the workspace in a new directory")
    parser.add_argument("--pnpm-cjs", type=Path, help="use Node with an existing pnpm.cjs")
    args = parser.parse_args()
    if os.name != "posix":
        parser.error("Run this optional symlink lab on Linux, macOS or WSL.")
    command = ["node", str(args.pnpm_cjs.absolute())] if args.pnpm_cjs else ["pnpm"]
    if args.out:
        args.out.mkdir(parents=True)
        lab(args.out.absolute(), command)
    else:
        with tempfile.TemporaryDirectory() as temporary:
            lab(Path(temporary), command)
