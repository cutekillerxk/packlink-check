"""Regressions for executable ZIPs, partial tar extraction and materialized links."""

import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipapp
from pathlib import Path
from unittest import mock

from packlink_check.inputs import MAX_SHEBANG

from .helpers import cli, report, tar_fixture, zip_fixture

ROOT = Path(__file__).resolve().parents[1]
SELECT_APP = ("--root", "app", "--extract-root-only")


class ExtractionTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name)
        self.path = self.scratch / "payload"

    def test_executable_python_zipapp_uses_bounded_zip_reader(self):
        source = self.scratch / "app"
        source.mkdir()
        (source / "__main__.py").write_text("raise RuntimeError('do not run')\n", encoding="utf8")
        zipapp.create_archive(
            source, self.path, interpreter="/usr/bin/env python3", compressed=True
        )
        status, data = report(self.path, "--require", "__main__.py")
        self.assertEqual(status, 0, data)
        self.assertEqual(data["input"], "zip")
        with mock.patch("packlink_check.inputs.MAX_ZIP_READ", 16):
            status, data = report(self.path)
            self.assertEqual(status, 2, data)
            self.assertIn("metadata read", data["error"])

    def test_single_bounded_shebang_and_zip_symlink(self):
        zip_fixture(self.path, [("outside", "../host")])
        raw = self.path.read_bytes()
        maximum = b"#!" + b"x" * (MAX_SHEBANG - 3) + b"\n"
        for header in (b"#!/usr/bin/python3\r\n", maximum):
            with self.subTest(size=len(header)):
                self.path.write_bytes(header + raw)
                status, data = report(self.path)
                self.assertEqual(status, 1, data)
                self.assertEqual(data["by_code"], {"outside": 1})
        for header in (maximum[:-1] + b"x\n", b"#!x\nother\n", b"#!x\0\n"):
            with self.subTest(size=len(header)):
                self.path.write_bytes(header + raw)
                self.assertEqual(report(self.path)[0], 2)

    def test_hashbang_tar_member_keeps_tar_detection(self):
        tar_fixture(self.path, [("#!script", b"test")])
        status, data = report(self.path, "--require", "#!script")
        self.assertEqual((status, data.get("input")), (0, "tar"))

    def test_full_unpack_vs_only_extracting_app(self):
        required = "node_modules/lib/index.js"
        for mode in ("w", "w:gz", "w:bz2"):
            with self.subTest(mode=mode):
                tar_fixture(
                    self.path,
                    [
                        ("cache/index.js", b"module.exports = 42"),
                        ("app/server.js", b"require('lib')"),
                        ("./app/" + required, (tarfile.LNKTYPE, "./cache/index.js")),
                    ],
                    mode=mode,
                )
                status, data = report(self.path, "--root", "app", "--require", required)
                self.assertEqual(status, 0, data)
                self.assertNotIn("tar_hard_links", data)
                status, data = report(self.path, *SELECT_APP, "--require", required)
                self.assertEqual(status, 1, data)
                self.assertEqual(data["by_code"], {"hardlink-outside": 1})
                self.assertEqual(
                    (data["links"], data["tar_hard_links"], data["checked"]), (0, 1, 1)
                )
                finding = data["findings"][0]
                self.assertEqual(finding["checks"], ["required", "tar-hard-link"])
                self.assertEqual((finding["path"], finding["at"]), (required, "cache/index.js"))
                status, text, _ = cli(self.path, *SELECT_APP)
                self.assertEqual(status, 1)
                self.assertIn("needs archive member 'cache/index.js'", text)

    def test_unavailable_dependencies_propagate_to_links_and_aliases(self):
        tar_fixture(
            self.path,
            [
                ("apps/data", b"text"),  # 'apps/' is outside the selected 'app/'.
                ("app/first", (tarfile.LNKTYPE, "apps/data")),
                ("app/second", (tarfile.LNKTYPE, "./app/first")),
                ("app/third", "second"),
                ("unselected/other", (tarfile.LNKTYPE, "app/second")),
            ],
        )
        status, data = report(self.path, "--root", "./app/", "--extract-root-only")
        self.assertEqual(status, 1, data)
        self.assertEqual(data["by_code"], {"hardlink-outside": 3})
        self.assertEqual([x["path"] for x in data["findings"]], ["first", "second", "third"])
        self.assertTrue(all(x["at"] == "apps/data" for x in data["findings"]))
        self.assertEqual(data["findings"][-1]["chain"], [{"path": "third", "target": "second"}])
        self.assertEqual(report(self.path, "--extract-root-only")[0], 0)

    def test_internal_hard_links_are_regular_files_after_extraction(self):
        tar_fixture(
            self.path,
            [
                ("app/data", b"text"),
                ("app/h", (tarfile.LNKTYPE, "app/data")),
                ("app/sub/h2", (tarfile.LNKTYPE, "app/h")),
                ("app/s", "sub/h2"),
            ],
        )
        status, data = report(self.path, *SELECT_APP)
        self.assertEqual(status, 0, data)
        self.assertEqual((data["links"], data["tar_hard_links"], data["checked"]), (1, 2, 3))
        status, data = report(self.path, *SELECT_APP, "--require", "sub/h2/")
        self.assertEqual((status, data["by_code"]), (1, {"not-directory": 1}))

    def test_missing_hard_link_member_still_invalidates_archive(self):
        tar_fixture(self.path, [("app/h", (tarfile.LNKTYPE, "missing"))])
        status, data = report(self.path, *SELECT_APP)
        self.assertEqual(status, 2)
        self.assertIn("prior regular file", data["error"])

    def test_zip_and_directory_are_unaffected(self):
        tree = self.scratch / "tree"
        (tree / "app").mkdir(parents=True)
        (tree / "app/server.js").touch()
        zip_fixture(self.path, [("app/server.js", b"code"), ("app/alias", "server.js")])
        for artifact in (tree, self.path):
            with self.subTest(artifact=artifact):
                args = (artifact, "--root", "app", "--require", "server.js")
                regular = report(*args)
                self.assertEqual(regular[0], 0)
                self.assertEqual(report(*args, "--extract-root-only"), regular)

    def test_empty_directory_cannot_prove_package_contents(self):
        source = self.scratch / "staging.tgz"
        tar_fixture(source, [("node_modules/pkg", "../vendor/pkg"), ("vendor/pkg/index.js", b"x")])
        zip_fixture(self.path, [("server.js", b"code"), ("node_modules/pkg/", None)])
        checks = (self.path, "--expect-links-from", source, "--require", "server.js")
        status, data = report(*checks)
        self.assertEqual(status, 0, data)
        self.assertEqual(data["source_links"], 1)
        entry = "node_modules/pkg/index.js"
        status, data = report(*checks, "--require", entry)
        self.assertEqual(status, 1, data)
        self.assertEqual(data["findings"][0]["at"], entry)

    def test_action_selective_extraction_and_safe_summary(self):
        tar_fixture(
            self.path,
            [
                ("private/data", b"data"),
                ("app/alias", (tarfile.LNKTYPE, "private/data")),
            ],
        )
        for flag, code, heading in [
            ("false", 0, "All checked paths resolved"),
            ("true", 1, "Issues found"),
            ("invalid", 2, "Incomplete"),
        ]:
            with self.subTest(flag=flag):
                summary = self.scratch / (flag + ".md")
                env = dict(
                    os.environ,
                    PACKLINK_ROOT="app",
                    PACKLINK_ARTIFACT=str(self.path),
                    PACKLINK_EXTRACT_ROOT_ONLY=flag,
                    PACKLINK_REQUIRE="alias",
                    PACKLINK_EXPECT="",
                    GITHUB_OUTPUT="",
                    GITHUB_STEP_SUMMARY=str(summary),
                )
                result = subprocess.run(
                    [sys.executable, "-I", "-B", "-X", "utf8", ROOT / "scripts/action.py"],
                    env=env,
                    cwd=self.scratch,
                    text=True,
                    encoding="utf8",
                    capture_output=True,
                    check=False,
                    timeout=30,
                )
                self.assertEqual(result.returncode, code, result.stdout)
                markdown = summary.read_text(encoding="utf8")
                self.assertIn(heading, markdown)
                self.assertNotIn("private/data", markdown)
                self.assertNotIn("alias", markdown)
                if code == 1:
                    self.assertIn("hardlink-outside", markdown)
                    self.assertIn("private/data", result.stdout)
