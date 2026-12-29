"""Compare predictions with actual filesystem effects in isolated temp trees."""

import os
import shutil
import subprocess
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

from packlink_check.inputs import Limits, scan
from packlink_check.model import resolve

from .helpers import report


class RelocationTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.workspace = Path(scratch.name) / "checkout"
        self.stage = self.workspace / "deploy"
        self.stage.mkdir(parents=True)
        self.isolated = Path(scratch.name) / "empty-machine" / "app"
        self.package = self.workspace / "packages/lib"
        self.package.mkdir(parents=True)
        (self.package / "index.js").write_text("module.exports = 'works';\n", encoding="utf8")
        (self.stage / "server.js").write_text(
            "console.log(require('@demo/lib'));\n", encoding="utf8"
        )

    def make_link(self, name, target):
        alias = self.stage / name
        alias.parent.mkdir(parents=True, exist_ok=True)
        try:
            # The target is stored verbatim in an NTFS reparse point. A POSIX
            # string containing "/" can be created but fails on actual access.
            alias.symlink_to(Path(target), target_is_directory=True)
        except (NotImplementedError, OSError) as exc:
            self.skipTest(f"native symlinks unavailable: {exc}")

    def archive(self):
        def portable_target(member):
            # Unlike an on-disk Windows link, the tar fixture targets POSIX.
            if member.issym():
                member.linkname = Path(member.linkname).as_posix()
            return member

        path = self.workspace / "deploy.tgz"
        with tarfile.open(path, "w:gz", dereference=False) as tar:
            tar.add(self.stage, arcname=".", filter=portable_target)
        return path

    def relocate(self):
        if os.name != "nt":
            shutil.copytree(self.stage, self.isolated, symlinks=True)
            return
        # Preserve the Windows directory-link flag, even when the destination
        # is dangling. copytree can re-create a dangling link as a file link.
        alias = Path("node_modules/@demo/lib")
        target = os.readlink(self.stage / alias)
        shutil.copytree(self.stage, self.isolated, ignore=shutil.ignore_patterns("node_modules"))
        (self.isolated / alias).parent.mkdir(parents=True)
        (self.isolated / alias).symlink_to(target, target_is_directory=True)

    def test_valid_here_broken_after_copy(self):
        self.make_link("node_modules/@demo/lib", "../../../packages/lib")
        entry = Path("node_modules/@demo/lib/index.js")
        # The checkout really resolves, so a host-side exists() check passes.
        self.assertEqual((self.stage / entry).read_text(), (self.package / "index.js").read_text())
        self.relocate()
        self.assertFalse((self.isolated / entry).exists())
        for artifact in (self.stage, self.archive(), self.isolated):
            with self.subTest(artifact=artifact):
                status, data = report(artifact, "--require", "server.js")
                self.assertEqual(status, 1, data)
                self.assertEqual(data["by_code"], {"outside": 1})
                self.assertEqual(data["findings"][0]["path"], "node_modules/@demo/lib")

    def test_fixed_copy_survives_packaging_and_relocation(self):
        shutil.copytree(self.package, self.stage / "vendor/lib")
        self.make_link("node_modules/@demo/lib", "../../vendor/lib")
        entry = Path("node_modules/@demo/lib/index.js")
        self.relocate()
        self.assertEqual(
            (self.isolated / entry).read_text(), (self.package / "index.js").read_text()
        )
        for artifact in (self.stage, self.archive(), self.isolated):
            with self.subTest(artifact=artifact):
                status, data = report(artifact, "--require", entry.as_posix())
                self.assertEqual(status, 0, data)
                self.assertEqual(data["links"], 1)

    def test_make_archive_can_replace_a_link_with_an_empty_directory(self):
        shutil.copytree(self.package, self.stage / "vendor/lib")
        package = "node_modules/@demo/lib"
        entry = package + "/index.js"
        self.make_link(package, "../../vendor/lib")
        self.assertTrue((self.stage / entry).is_file())
        archive = shutil.make_archive(str(self.workspace / "release"), "zip", root_dir=self.stage)
        with zipfile.ZipFile(archive) as stored:
            self.assertTrue(stored.getinfo(package + "/").is_dir())
            self.assertNotIn(entry, stored.namelist())
        checks = (archive, "--expect-links-from", self.stage, "--require", "server.js")
        self.assertEqual(report(*checks)[0], 0)
        status, data = report(*checks, "--require", entry)
        self.assertEqual(status, 1, data)
        self.assertEqual(data["by_code"], {"missing": 1})
        self.assertEqual(data["findings"][0]["path"], entry)

    @unittest.skipUnless(os.name == "nt", "Windows junctions only")
    def test_junction_reports_absolute_without_traversing(self):
        env = dict(os.environ, TARGET=str(self.package), JUNCTION=str(self.stage / "junction"))
        subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "$ErrorActionPreference='Stop'; New-Item -ItemType Junction "
                "-Path $env:JUNCTION -Target $env:TARGET | Out-Null",
            ],
            env=env,
            check=True,
            capture_output=True,
        )
        self.assertTrue((self.stage / "junction/index.js").is_file())
        status, data = report(self.stage)
        self.assertEqual(status, 1, data)
        self.assertEqual(data["by_code"], {"absolute": 1})
        self.assertEqual(data["entries"], 2)
        self.assertNotIn(str(self.package), str(data))

    @unittest.skipUnless(os.name == "posix", "uses POSIX stat semantics")
    def test_resolver_agrees_with_native_stat_inside_the_root(self):
        for directory in ("a", "b"):
            (self.stage / directory).mkdir()
            (self.stage / directory / "item").touch()
        self.make_link("a/tob", "../b")
        self.make_link("b/toa", "../a")
        self.make_link("here", ".")
        self.make_link("a/partial", "../absent/../a")
        self.make_link("loop-a", "loop-b")
        self.make_link("loop-b", "loop-a")
        tree = scan(self.stage, Limits()).tree
        prefixes = (
            "here",
            "a",
            "b",
            "a/tob",
            "b/toa",
            "here/a/tob",
            "a/tob/toa",
            "a/item",
            "b/item",
            "a/partial",
            "loop-a",
            "absent",
        )
        suffixes = ("", "/", "/item", "/here/item", "/toa/item", "/tob", "/x", "/x/../item", "/.")
        for prefix in prefixes:
            for suffix in suffixes:
                name = prefix + suffix
                # Preserve the trailing slash and '/.' for the kernel.
                try:
                    os.stat(os.path.join(self.stage, name))
                except OSError:
                    native = False
                else:
                    native = True
                with self.subTest(name=name):
                    self.assertEqual(resolve(tree, name) is None, native)
