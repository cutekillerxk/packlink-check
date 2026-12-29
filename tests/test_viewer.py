import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from scripts.release import release
from scripts.viewer import build, samples


class ViewerTests(unittest.TestCase):
    def test_release_manifest_covers_both_downloads(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            lines = release(root).read_text(encoding="ascii").splitlines()
            self.assertEqual(len(lines), 2)
            for name, row in zip(("packlink-check.pyz", "packlink-check.html"), lines, strict=True):
                self.assertEqual(
                    row, hashlib.sha256((root / name).read_bytes()).hexdigest() + "  " + name
                )

    def test_reports_use_cli_grouping_keys(self):
        with tempfile.TemporaryDirectory() as folder:
            reports = samples(Path(folder))
        main = reports["shared"]
        self.assertEqual(main["by_code"], {"missing": 4, "case-mismatch": 1})
        stops = {(f["code"], f["at"]) for f in main["findings"]}
        self.assertEqual(stops, {("missing", "vendor/shared"), ("case-mismatch", "vendor/logger")})
        self.assertEqual(reports["omitted"]["source_links"], 1)
        self.assertEqual(reports["outside"]["by_code"], {"outside": 1})
        self.assertEqual(reports["portable"]["issues"], 0)

    def test_single_file_is_stable_and_has_no_local_build_paths(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            a = build(root / "a").read_bytes()
            b = build(root / "b").read_bytes()
        self.assertEqual(a, b)
        html = a.decode("utf8")
        self.assertIn("connect-src 'none'", html)
        self.assertNotIn("<script src", html)
        self.assertNotIn("@@SCRIPT", html)
        self.assertNotIn(folder, html)
        payload = json.loads(html.split("<script>const DATA=", 1)[1].split(";\n", 1)[0])
        self.assertEqual(payload["reports"]["shared"]["issues"], 5)

    def test_pnpm_public_reports_hide_absolute_targets_and_retain_the_same_names(self):
        with tempfile.TemporaryDirectory() as folder:
            page = build(Path(folder)).read_text(encoding="utf-8")
        payload = json.loads(page.split("<script>const DATA=", 1)[1].split(";\n", 1)[0])
        before, after = (payload["reports"][key] for key in ("pnpm", "pnpm-fixed"))
        self.assertEqual(before["by_code"], {"absolute": 4})
        self.assertEqual(after["status"], "ok")
        self.assertEqual((before["entries"], after["entries"]), (778, 546))
        self.assertEqual((before["checked"], after["checked"]), (4, 4))
        prefix = "dist/node_modules/.bin/"
        self.assertEqual(
            {f["path"] for f in before["findings"]},
            {prefix + name for name in payload["targets"]},
        )
        for finding in before["findings"]:
            self.assertEqual(finding["chain"][-1]["target"], "<absolute>")
        self.assertTrue(all(t.startswith("../") for t in payload["targets"].values()))
