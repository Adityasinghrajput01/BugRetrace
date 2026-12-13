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
        self.git("add", "-A")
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
        name, lines, changed, old, removed = next(ai.changes(self.root, self.base))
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
            source="4",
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
                side_effect=[[finding, finding, dict(finding, source="invented")], []],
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
            item = dict(source="1", failure=msg, suggestion="increase", test="retry")
            self.assertIsNone(ai.validate(item, ["pass"], {1}))

    def test_ambiguous_or_unchanged(self):
        item = dict(source="1", failure="x", suggestion="y", test="z")
        self.assertIsNone(ai.validate(item, ["pass", "pass"], {2}))
        self.assertIsNone(ai.validate(item, ["pass", "return"], {2}))

    def test_no_cap_or_truncation(self):
        large = "a" * 501000 + "END_OF_CHANGE"
        self.path.write_text(
            "import os\n"
            + "".join(f"def f{i}(): return {i}\n" for i in range(10))
            + f"blob = '{large}'\nif broken:\n"
        )
        self.commit()
        name, lines, touched, old, removed = next(ai.changes(self.root, self.base))
        chunks = list(ai.windows(lines, touched))
        self.assertGreater(len(chunks), 5)
        self.assertEqual(set.union(*(ids for _, ids in chunks)), touched)
        self.assertTrue(all(len(t.encode()) <= ai.BATCH_BYTES for t, _ in chunks))
        self.assertIn("1* import os", chunks[0][0])
        self.assertIn("if broken:", chunks[-1][0])
        parts = [
            row.split("* ", 1)[1]
            for t, _ in chunks
            for row in t.splitlines()
            if row.startswith("12* ")
        ]
        self.assertEqual("".join(parts), lines[11])
        with (
            patch.object(ai, "infer", return_value=[]) as model,
            patch.object(os, "environ", {}),
            redirect_stdout(StringIO()),
        ):
            self.assertEqual(ai.review(self.root, self.base, "", "test"), 0)
            self.assertEqual(
                model.call_count, len(chunks) + len(list(ai.windows(old, removed)))
            )

    def test_deleted_file(self):
        self.git("rm", "-q", "orders.py")
        self.commit()
        with (
            patch.object(ai, "infer", return_value=[]) as model,
            patch.object(os, "environ", {}),
            redirect_stdout(StringIO()),
        ):
            self.assertEqual(ai.review(self.root, self.base, "", "test"), 0)
            self.assertIn("db.insert()", model.call_args.args[2])
            self.assertIn("REMOVED", model.call_args.args[2])

    def test_diff_uses_commits_and_continues_after_failure(self):
        self.path.write_text("UNCOMMITTED")
        with (
            patch.object(
                ai, "infer", side_effect=[ValueError(), ValueError(), []]
            ) as model,
            patch.object(os, "environ", {}),
            redirect_stdout(StringIO()),
        ):
            self.assertEqual(ai.review(self.root, self.base, "", "test"), 2)
            self.assertEqual(model.call_count, 3)
            self.assertNotIn("UNCOMMITTED", model.call_args_list[0].args[2])

    def test_line_numbers_are_constrained(self):
        with patch.object(ai.urllib.request, "urlopen") as call:
            call.return_value.__enter__.return_value.read.return_value = (
                b'{"done":true,"response":"{\\"findings\\":[]}"}'
            )
            self.assertEqual(
                ai.infer("http://localhost", "test", "1  foo\n2* pass\n3* pass"), []
            )
            schema = ai.json.loads(call.call_args.args[0].data)["format"]
            self.assertEqual(
                schema["properties"]["findings"]["items"]["properties"]["source"][
                    "enum"
                ],
                ["2", "3"],
            )
