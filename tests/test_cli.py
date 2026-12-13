import json
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from bugretrace import spec

ROOT = Path(__file__).resolve().parents[1]


class Integration(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.d = Path(folder.name)
        self.source = self.d / "pricing.py"
        self.doc = self.d / "requirements.md"
        for f in (self.source, self.doc):
            shutil.copy(ROOT / "examples" / f.name, f)

    def cli(self, *args, code=0, answer=""):
        result = subprocess.run(
            [sys.executable, "-m", "bugretrace", args[0], str(self.d), *args[1:]],
            input=answer,
            text=True,
            capture_output=True,
            timeout=20,
            cwd=ROOT,
        )
        self.assertEqual(result.returncode, code, result.stderr + result.stdout)
        return result.stdout

    def test_workflow(self):
        before = self.doc.read_bytes()
        self.cli("init")
        self.assertEqual(self.doc.read_bytes(), before)
        report = json.loads(self.cli("test", "--json", code=1))
        self.assertEqual(len(report["patches"]), 2)
        self.assertIn("qualifies(1000)", self.cli("explain"))
        self.assertIn("4 fail", self.cli("debug", code=1))
        old = self.source.read_bytes()
        self.cli("fix", answer="n\n", code=1)
        self.assertEqual(old, self.source.read_bytes())
        self.cli("fix", answer="y\n")
        self.assertEqual(
            old, next((self.d / ".bugretrace/backups").iterdir()).read_bytes()
        )
        self.assertIn("6 pass", self.cli("test", "--trusted"))
        self.cli("watch", "--once")

    def test_never_import_by_default(self):
        self.source.write_text(
            "raise Exception('unexpected import')\ndef total(a,b): return a*b"
        )
        self.doc.write_text("total(3,4) -> 12")
        self.cli("test")

    def test_loop(self):
        self.source.write_text(
            "def f(xs):\n    s=0\n    for x in xs: s+=x\n    return s"
        )
        self.doc.write_text("f([1,2]) -> 3")
        self.assertIn("blocked", self.cli("test", code=2))
        self.cli("test", "--trusted")

    def test_syntax(self):
        self.source.write_text("def bad(:")
        self.assertIn("syntax", self.cli("test", code=1))

    def test_export(self):
        out = self.d / "regression.md"
        self.cli("test", "--export", str(out), code=1)
        self.assertEqual(len(out.read_text().splitlines()), 6)
        self.cli("test", "-r", str(out), code=1)

    def test_empty(self):
        self.doc.unlink()
        self.cli("init")
        self.cli("test", code=2)

    def test_suite(self):
        self.doc.unlink()
        (self.d / "test_sample.py").write_text(
            "import unittest\nclass Sample(unittest.TestCase):\n def test_ok(self): self.assertTrue(True)"
        )
        self.cli("test", "--suite")

    def test_watch(self):
        report = self.d / ".bugretrace/report.json"
        process = subprocess.Popen(
            [sys.executable, "-m", "bugretrace", "watch", str(self.d)],
            cwd=ROOT,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            for expected in (6, 1):
                for i in range(100):
                    if (
                        report.exists()
                        and len(json.loads(report.read_text())["tests"]) == expected
                    ):
                        break
                    time.sleep(0.1)
                else:
                    self.fail("Watch did not refresh report")
                self.doc.write_text("total(2,2) -> 4")
        finally:
            process.terminate()
            process.wait(timeout=5)

    def test_conflicting(self):
        with self.assertRaises(ValueError):
            spec.cases("f(1) -> 1\nf(1) -> 2", [])

    def test_local_model(self):
        with patch(
            "bugretrace.spec.ask",
            return_value={"function": "f", "args": [2], "expected": 4},
        ):
            self.assertEqual(
                spec.cases("double", ["f(x)"], "demo"), ([["f", [2], 4]], [])
            )

    def test_rules(self):
        for text, values in [
            ("at least 10", [False, True, True]),
            ("above 10", [False, False, True]),
            ("at most 10", [True, True, False]),
            ("below 10", [True, False, False]),
        ]:
            rows, _ = spec.cases("f is true " + text, [])
            self.assertEqual([r[2] for r in rows], values)
