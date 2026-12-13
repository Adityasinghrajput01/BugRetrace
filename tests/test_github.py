import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from bugretrace.github import configure
from bugretrace.github_check import run


class GithubTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.doc = self.root / "requirements.md"
        self.src = self.root / "price.py"
        self.src.write_text("def total(a,b):\n    return a+b\n")
        self.doc.write_text("total(2,3) -> 6\ntotal(3,3) -> 9\n")

    def check_result(self, expected):
        output = StringIO()
        summary = self.root / "summary.txt"
        with (
            patch.object(
                os,
                "environ",
                {"GITHUB_ACTIONS": "true", "GITHUB_STEP_SUMMARY": str(summary)},
            ),
            redirect_stdout(output),
        ):
            self.assertEqual(run(self.root), expected)
        return output.getvalue(), summary.read_text(encoding="utf-8")

    def test_recommendation_and_recheck(self):
        output, summary = self.check_result(1)
        self.assertIn("::error file=price.py,line=2", output)
        self.assertIn("return a*b", summary)
        self.assertIn("return a+b", self.src.read_text())
        self.src.write_text("def total(a,b):\n    return a*b\n")
        self.assertIn("2/2 examples passed", self.check_result(0)[0])

    def test_incomplete(self):
        self.src.write_text("def total(a,b):\n    return other(a,b)\n")
        self.assertIn("could not be checked", self.check_result(1)[0])
        self.doc.write_text("# empty")
        self.assertIn("No runnable examples", self.check_result(1)[0])

    def test_syntax_and_static(self):
        self.doc.unlink()
        self.assertIn("Static checks only", self.check_result(0)[0])
        self.src.write_text("def f(:")
        self.assertIn("file=price.py,line=1", self.check_result(1)[0])

    def test_output_escaping(self):
        self.doc.write_text("<b>100% ::warning::</b>")
        out, summary = self.check_result(1)
        self.assertIn("100%25", out)
        self.assertIn("&lt;b&gt;", summary)

    def test_generated_workflow(self):
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        with redirect_stdout(StringIO()):
            configure(self.root)
            configure(self.root)
        workflow = self.root / ".github/workflows/bugretrace.yml"
        self.assertIn("push, pull_request", workflow.read_text())
        self.assertIn("persist-credentials: false", workflow.read_text())
        self.assertIn("--no-deps", workflow.read_text())
        self.assertTrue((self.root / ".github/bugretrace_check.py").is_file())
        workflow.write_text("custom")
        with self.assertRaises(ValueError):
            configure(self.root)
        self.assertEqual(workflow.read_text(), "custom")
