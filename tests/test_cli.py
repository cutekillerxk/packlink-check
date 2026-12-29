import tempfile
import unittest
from pathlib import Path

from .helpers import cli, report, tar_fixture, zip_fixture


class CommandTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.source = self.root / "before.tar"
        self.final = self.root / "after.zip"

    def test_missing_link_after_pack(self):
        tar_fixture(self.source, [("lib", b"code"), ("alias", "lib")])
        zip_fixture(self.final, [("pkg/lib", b"code")])
        self.assertEqual(report(self.final, "--root", "pkg")[0], 0)
        status, data = report(
            self.final,
            "--root",
            "pkg",
            "--expect-links-from",
            self.source,
        )
        self.assertEqual(status, 1)
        self.assertEqual(data["links"], 0)
        self.assertEqual(data["source_links"], 1)
        self.assertEqual(data["by_code"], {"missing": 1})
        self.assertEqual(data["findings"][0]["checks"], ["source-link"])

    def test_materialized_file_is_acceptable(self):
        tar_fixture(self.source, [("lib", b"code"), ("alias", "lib")])
        zip_fixture(self.final, [("alias", b"code")])
        status, data = report(self.final, "--expect-links-from", self.source)
        self.assertEqual(status, 0)
        self.assertEqual(data["checked"], 1)

    def test_checks_deduplicate_roles(self):
        tar_fixture(self.source, [("a", "x")])
        zip_fixture(self.final, [("a", "missing")])
        status, data = report(
            self.final, "--expect-links-from", self.source, "--require", "a", "--require", "./a"
        )
        self.assertEqual(status, 1)
        self.assertEqual(data["checked"], 1)
        self.assertEqual(data["findings"][0]["checks"], ["link", "required", "source-link"])

    def test_sorted_finding_limit_does_not_change_totals(self):
        tar_fixture(self.source, [("z", "absent"), ("b", "/tmp"), ("a", "../target")])
        status, data = report(self.source, "--limit", 1)
        self.assertEqual(status, 1)
        self.assertEqual(data["schema"], 1)
        self.assertEqual(data["findings"][0]["path"], "a")
        self.assertEqual(data["issues"], 3)
        self.assertEqual(data["omitted"], 2)
        self.assertEqual(data["by_code"], {"absolute": 1, "missing": 1, "outside": 1})
        self.assertIn("2 more issues", cli(self.source, "--limit", 1)[1])

    def test_missing_requirement_even_with_no_links(self):
        (self.root / "server.js").write_text("example", encoding="utf8")
        status, output, errors = cli(self.root, "--require", "SERVER.js")
        self.assertEqual(status, 1)
        self.assertEqual(errors, "")
        self.assertIn("[case-mismatch]", output)
        self.assertIn("packaged spelling: 'server.js'", output)

    def test_empty_reports_explicit_noop(self):
        status, output, errors = cli(self.root)
        self.assertEqual((status, errors), (0, ""))
        self.assertIn("No links or required paths", output)

    def test_require_directory_keeps_trailing_component(self):
        (self.root / "file").touch()
        (self.root / "folder").mkdir()
        for target in (self.root, self.final, self.source):
            if target != self.root:
                create = zip_fixture if target == self.final else tar_fixture
                create(
                    target,
                    [
                        ("file", b"hello"),
                        ("folder/", None),
                        ("to-file", "file"),
                        ("to-folder", "folder"),
                    ],
                )
            for suffix in ("/", "/.", "/./", "//."):
                with self.subTest(target=target, suffix=suffix):
                    status, data = report(target, "--require", "file" + suffix, "--require", "file")
                    self.assertEqual(status, 1, data)
                    self.assertEqual(data["by_code"], {"not-directory": 1})
                    self.assertEqual(data["required"], 1)
                    self.assertEqual(report(target, "--require", "folder" + suffix)[0], 0)
                    if target != self.root:
                        self.assertEqual(report(target, "--require", "to-file" + suffix)[0], 1)
                        self.assertEqual(report(target, "--require", "to-folder" + suffix)[0], 0)

    def test_bad_scope_or_requirement_fails_as_input(self):
        for flag, value in [("--root", "absent"), ("--require", "../outside")]:
            with self.subTest(flag=flag):
                status, data = report(self.root, flag, value)
                self.assertEqual(status, 2)
                self.assertEqual(data["status"], "error")

    def test_escape_newlines_and_terminal_codes(self):
        tar_fixture(self.source, [("bad\nname", "bad\x1b[2Jtarget")])
        status, output, _ = cli(self.source)
        self.assertEqual(status, 1)
        self.assertIn(r"bad\nname", output)
        self.assertNotIn("\x1b", output)
