import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from bugretrace import llm_review as ai


class ReviewTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.git("init", "-q")
        self.path = self.root / "orders.py"
        self.path.write_text('def save(db):\n    db.insert()\n    return "saved"\n')
        self.commit()
        self.base = self.git("rev-parse", "HEAD")
        self.path.write_text(
            'def save(db):\n    try:\n        db.insert()\n    except Exception:\n        pass\n    return "saved"\n'
        )
        self.commit()

    def git(self, *args):
        return subprocess.check_output(
            ["git", "-C", str(self.root), *args], text=True
        ).strip()

    def commit(self):
        self.git("add", "orders.py")
        self.git(
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.invalid",
            "commit",
            "-qm",
            "fixture",
        )

    def test_changed_lines(self):
        name, lines, changed = next(ai.changes(self.root, self.base))
        self.assertEqual(name, "orders.py")
        self.assertEqual(changed, {2, 3, 4, 5})
        self.assertIn(4, ai.ignored_errors(lines, changed))
        self.assertEqual(ai.ignored_errors(lines, {6}), {})
        self.assertIn('return "saved"', next(ai.windows(lines, changed))[0])

    def test_no_changes(self):
        with (
            patch.object(ai, "infer") as model,
            patch.object(os, "environ", {"GITHUB_STEP_SUMMARY": ""}),
        ):
            ai.review(self.root, self.git("rev-parse", "HEAD"), "", "test")
            model.assert_not_called()

    def test_advisory(self):
        summary = self.root / "summary"
        finding = dict(
            source="except Exception:",
            failure="Insert fails\n::error::bad",
            suggestion="Propagate the failure",
            test="Mock a failed insert",
        )
        before = self.path.read_bytes()
        output = StringIO()
        with (
            patch.object(
                ai,
                "infer",
                return_value=[finding, finding, dict(finding, source="invented")],
            ),
            patch.object(
                os,
                "environ",
                {"GITHUB_ACTIONS": "true", "GITHUB_STEP_SUMMARY": str(summary)},
            ),
            redirect_stdout(output),
        ):
            self.assertEqual(ai.review(self.root, self.base, "", "test"), 0)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertIn("::warning file=orders.py,line=4", output.getvalue())
        self.assertNotIn("::error::", output.getvalue())
        self.assertNotIn("Mock a failed insert", output.getvalue())
        self.assertEqual(summary.read_text().count("Mock a failed insert"), 1)
        self.assertIn("1 unsupported", summary.read_text())

    def test_speculative_claim(self):
        for msg in (
            "The server is not defined",
            "The --base flag is missing",
            "The timeout may not be enough",
        ):
            item = dict(source="pass", failure=msg, suggestion="increase", test="retry")
            self.assertIsNone(ai.validate(item, ["pass"], {1}))

    def test_ambiguous_or_unchanged(self):
        item = dict(source="pass", failure="x", suggestion="y", test="z")
        self.assertIsNone(ai.validate(item, ["pass", "pass"], {1, 2}))
        self.assertIsNone(ai.validate(item, ["pass", "return"], {2}))
