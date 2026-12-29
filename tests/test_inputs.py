import os
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from packlink_check.inputs import Limits, scan
from packlink_check.model import FILE, InputError

from .helpers import cli, report, tar_fixture, zip_fixture


class InputTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.artifact = self.root / "payload"
        self.entries = [
            ("./package/server.js", b"hello"),
            ("package/node_modules/dep", "../store/模块"),
            ("package/store/模块/index.js", b"data"),
            ("package/bin", "node_modules/dep/index.js"),
            ("package/empty/", None),
        ]

    def assert_readable(self, kind):
        status, data = report(
            self.artifact,
            "--root",
            "package",
            "--require",
            "server.js",
            "--require",
            "node_modules/dep/index.js",
        )
        self.assertEqual(status, 0, data)
        self.assertEqual(data["input"], kind)
        self.assertEqual(data["links"], 2)
        self.assertEqual(data["checked"], 4)
        self.assertEqual(data["entries"], 8)

    def test_tar_formats(self):
        for mode, kind in [("w", "tar"), ("w:gz", "tar.gz"), ("w:bz2", "tar.bz2")]:
            with self.subTest(kind=kind):
                tar_fixture(self.artifact, self.entries, mode=mode)
                self.assert_readable(kind)

    def test_long_tar_paths_and_links(self):
        stem = "很长" * 65
        for fmt in [tarfile.GNU_FORMAT, tarfile.PAX_FORMAT]:
            with self.subTest(fmt=fmt):
                tar_fixture(self.artifact, [(stem, b"a"), ("alias", stem)], fmt=fmt)
                self.assertEqual(report(self.artifact)[0], 0)

    def test_zip_metadata(self):
        for compression in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            for use64 in (False, True):
                with self.subTest(compression=compression, force_zip64=use64):
                    zip_fixture(
                        self.artifact, self.entries, compression=compression, force_zip64=use64
                    )
                    self.assert_readable("zip")

    def test_does_not_open_zip_file_bodies(self):
        zip_fixture(self.artifact, [("readme", b"opaque")])
        with mock.patch.object(zipfile.ZipFile, "open", side_effect=AssertionError("read body")):
            self.assertEqual(report(self.artifact, "--require", "readme")[0], 0)

    def test_bad_zip_link_is_not_a_pass(self):
        zip_fixture(self.artifact, [("alias", "valid")])
        self.artifact.write_bytes(self.artifact.read_bytes().replace(b"valid", b"other", 1))
        status, data = report(self.artifact)
        self.assertEqual(status, 2)
        self.assertIn("CRC", data["error"])

    def test_zip_link_size_and_compression_limits(self):
        zip_fixture(self.artifact, [("a", "x" * 4097)])
        self.assertIn("oversized", report(self.artifact)[1]["error"])
        zip_fixture(self.artifact, [("a", "missing")], compression=zipfile.ZIP_BZIP2)
        self.assertIn("compression", report(self.artifact)[1]["error"])

    def test_hard_links_are_archive_root_relative(self):
        tar_fixture(
            self.artifact,
            [
                ("base/a", b"hello"),
                ("nested/b", (tarfile.LNKTYPE, "./base/a")),
                ("nested/c", (tarfile.LNKTYPE, "nested/b")),
            ],
        )
        tree = scan(self.artifact, Limits()).tree
        self.assertIs(tree.entries["nested/c"], FILE)
        self.assertEqual(tree.links(), [])

    def test_invalid_tar_hard_link(self):
        for target in ("missing", "symlink", "future"):
            tar_fixture(
                self.artifact,
                [
                    ("symlink", "."),
                    ("hard", (tarfile.LNKTYPE, target)),
                    ("future", b"file"),
                ],
            )
            with self.subTest(target=target):
                self.assertEqual(report(self.artifact)[0], 2)

    def test_traversal_and_conflicts_fail_before_extraction(self):
        for build in (zip_fixture, tar_fixture):
            for entries in (
                [("../not-allowed", b"bad")],
                [("x", "somewhere"), ("x/a", b"bad")],
                [("x", b"a"), ("./x", b"b")],
            ):
                with self.subTest(build=build.__name__, entries=entries):
                    build(self.artifact, entries)
                    self.assertEqual(report(self.artifact)[0], 2)
                    self.assertEqual(list(self.root.iterdir()), [self.artifact])

    def test_limits_real_and_implicit_entries(self):
        for build in (zip_fixture, tar_fixture):
            for entries in ([("a/b/c", b"x")], [("a", b"x"), ("b", b"y")]):
                with self.subTest(build=build.__name__, entries=entries):
                    build(self.artifact, entries)
                    status, data = report(self.artifact, "--max-entries", 1)
                    self.assertEqual(status, 2, data)
                    self.assertIn("more than 1", data["error"])

    def test_budget_counts_uncompressed_tar_offsets(self):
        tar_fixture(self.artifact, [("large", bytes(1024 * 1024))], mode="w:gz")
        self.assertLess(self.artifact.stat().st_size, 10_000)
        status, data = report(self.artifact, "--max-tar-mib", 1)
        self.assertEqual(status, 2)
        self.assertIn("--max-tar-mib", data["error"])

    def test_rejects_oversized_metadata_before_read(self):
        item = tarfile.TarInfo("long-path")
        item.type = tarfile.GNUTYPE_LONGNAME
        item.size = 8 * 1024 * 1024
        self.artifact.write_bytes(item.tobuf())
        self.assertIn("metadata read", report(self.artifact)[1]["error"])

    def test_bad_tar_header_after_valid_member(self):
        tar_fixture(self.artifact, [("first", b""), ("second", b"")])
        raw = bytearray(self.artifact.read_bytes())
        raw[512] = ord("!")
        self.artifact.write_bytes(raw)
        self.assertEqual(report(self.artifact)[0], 2)

    def test_unrecognized_input(self):
        for data in [b"", b"not an archive", b"PK\x03\x04", b"\x1f\x8b", b"\xfd7zXZ\x00"]:
            with self.subTest(data=data):
                self.artifact.write_bytes(data)
                status, info = report(self.artifact)
                self.assertEqual(status, 2)
                self.assertEqual(info["status"], "error")

    def test_missing_source(self):
        status, output, errors = cli(self.root / "not-there")
        self.assertEqual(status, 2)
        self.assertEqual(output, "")
        self.assertIn("not-there", errors)

    def test_unsupported_special_files(self):
        tar_fixture(self.artifact, [("pipe", (tarfile.FIFOTYPE, ""))])
        with self.assertRaisesRegex(InputError, "unsupported tar"):
            scan(self.artifact, Limits())
        if hasattr(os, "mkfifo"):
            try:
                os.mkfifo(self.root / "pipe")
            except OSError:
                self.skipTest("temporary volume does not support FIFOs")
            with self.assertRaisesRegex(InputError, "special file"):
                scan(self.root, Limits())

    def test_zip_budget(self):
        zip_fixture(self.artifact, self.entries)
        with mock.patch("packlink_check.inputs.MAX_ZIP_READ", 128):
            self.assertIn("metadata read", report(self.artifact)[1]["error"])

    def test_no_writes_when_scanning(self):
        tar_fixture(self.artifact, self.entries)
        with mock.patch.object(tarfile.TarFile, "extractall", side_effect=AssertionError):
            self.assert_readable("tar")
        self.assertEqual(list(self.root.iterdir()), [self.artifact])
