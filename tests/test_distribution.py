import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from examples.demo import fixture
from scripts.build import build

from .helpers import report, tar_fixture

ROOT = Path(__file__).resolve().parents[1]


class DistributionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.scratch = Path(temporary.name)

    def execute(self, *args, env=None):
        return subprocess.run(
            [sys.executable, "-I", "-B", "-X", "utf8", *args],
            cwd=self.scratch,
            text=True,
            encoding="utf-8",
            capture_output=True,
            env=env,
            check=False,
            timeout=30,
        )

    def test_deterministic_build_and_isolated_startup(self):
        artifact = build(self.scratch)
        other = build(self.scratch / "repeat")
        self.assertEqual(artifact.read_bytes(), other.read_bytes())
        digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
        self.assertEqual(
            (self.scratch / "SHA256SUMS").read_text(encoding="ascii"),
            f"{digest}  packlink-check.pyz\n",
        )
        result = self.execute(artifact, artifact, "--require", "__main__.py", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["input"], "zip")
        result = self.execute(artifact, artifact, "--require", "missing")
        self.assertEqual(result.returncode, 1)
        result = self.execute(artifact, self.scratch / "missing")
        self.assertEqual(result.returncode, 2)

    def test_demo(self):
        result = self.execute(ROOT / "examples/demo.py")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("All three example outcomes matched", result.stdout)

    def test_documented_report_matches_the_cli(self):
        sample = fixture(self.scratch, "outside")
        status, data = report(sample, "--require", "server.js")
        reference = (ROOT / "docs/reference.md").read_text(encoding="utf8")
        fence = "```"
        published = reference.split(fence + "json", 1)[1].split(fence, 1)[0]
        self.assertEqual(status, 1)
        self.assertEqual(json.loads(published), data)

    def test_action_arguments_outputs_and_log_safety(self):
        name = "--odd name.tgz"
        output = self.scratch / "summary"
        markdown = self.scratch / "job.md"
        tar_fixture(
            self.scratch / name,
            [
                ("app/-a", b"one"),
                ("app/b", b"two"),
                ("app/sub/lib", "../-a"),
                ("app/##[warning]bad", "missing"),
            ],
        )
        env = dict(
            os.environ,
            PACKLINK_ARTIFACT=name,
            PACKLINK_ROOT="app",
            PACKLINK_REQUIRE="-a\nb\nsub/lib\n",
            PACKLINK_EXPECT="",
            GITHUB_OUTPUT=str(output),
            GITHUB_STEP_SUMMARY=str(markdown),
        )
        result = self.execute(ROOT / "scripts/action.py", env=env)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(
            output.read_text(encoding="utf-8").splitlines(),
            ["status=issues", "issues=1", "links=2"],
        )
        lines = result.stdout.splitlines()
        self.assertTrue(lines[0].startswith("::stop-commands::"))
        token = lines[0].split("::")[-1]
        self.assertEqual(lines[-1], f"::{token}::")
        self.assertIn("##[warning]bad", result.stdout)
        self.assertIn("4 paths checked", result.stdout)
        job = markdown.read_text(encoding="utf-8")
        self.assertIn("Issues found", job)
        self.assertIn("`missing`", job)
        self.assertIn("| 2 | 4 | 1 |", job)
        self.assertNotIn("##[warning]", job)
        self.assertNotIn(name, job)

    def test_job_summary_handles_empty_success_and_incomplete(self):
        for artifact, paths, code, expected in [
            ("ok.tgz", "", 0, "No paths checked"),
            ("ok.tgz", "server.js", 0, "All checked paths resolved"),
            ("private-name.zip", "", 2, "Incomplete"),
        ]:
            with self.subTest(expected=expected):
                markdown = self.scratch / "job.md"
                markdown.write_text("", encoding="utf-8")
                tar_fixture(self.scratch / "ok.tgz", [("server.js", b"code")])
                env = dict(
                    os.environ,
                    PACKLINK_ARTIFACT=artifact,
                    PACKLINK_ROOT=".",
                    PACKLINK_REQUIRE=paths,
                    PACKLINK_EXPECT="",
                    GITHUB_OUTPUT="",
                    GITHUB_STEP_SUMMARY=str(markdown),
                )
                result = self.execute(ROOT / "scripts/action.py", env=env)
                self.assertEqual(result.returncode, code, result.stderr)
                job = markdown.read_text(encoding="utf-8")
                self.assertIn(expected, job)
                self.assertNotIn(artifact, job)
                self.assertNotIn("server.js", job)
