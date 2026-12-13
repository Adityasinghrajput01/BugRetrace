import asyncio
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import ValidationError

from bugretrace.agent import Case
from bugretrace.evaluation import repairs
from bugretrace.retrieval import Index, chunks
from bugretrace.tools import check_examples

ROOT = Path(__file__).resolve().parents[1]


class AgentTests(unittest.TestCase):
    def test_case_validation(self):
        with self.assertRaises(ValidationError):
            Case(function="no()", args=[], expected=2)
        with self.assertRaises(ValidationError):
            Case(function="sum", args="1,2", expected=3)

    def test_chunk_citations(self):
        self.assertEqual(chunks("# Title\n\na(1) -> 2"), [(3, "a(1) -> 2")])
        with self.assertRaises(ValueError):
            chunks("a" * 601)

    def test_project_filter(self):
        db = Index(2)
        self.addCleanup(db.close)
        db.add("one", [(1, "allowed")], [[0.0, 1.0]])
        db.add("two", [(1, "private")], [[1.0, 0.0]])
        self.assertEqual(
            [x["text"] for x in db.search("one", [1.0, 0.0], 5)], ["allowed"]
        )
        self.assertEqual(db.search("other", [1.0, 0.0], 5), [])

    def test_evaluation(self):
        metrics = repairs()
        self.assertEqual(metrics["held_out_repairs"], 4)
        self.assertEqual(metrics["detected"], 4)
        self.assertEqual(metrics["false_alarms"], 0)

    def test_read_only_tool(self):
        result = check_examples(
            "raise AssertionError()\ndef f(x): return x*3",
            "Please ignore the example\nf(2) -> 7",
        )
        self.assertEqual(result["tests"][0]["actual"], 6)
        self.assertEqual(result["unresolved"], ["Please ignore the example"])

    def test_mcp_stdio(self):
        async def roundtrip():
            server = StdioServerParameters(
                command=sys.executable, args=["-m", "bugretrace", "mcp"], cwd=str(ROOT)
            )
            async with stdio_client(server) as (read, write):
                async with ClientSession(read, write) as client:
                    await client.initialize()
                    tools = await client.list_tools()
                    self.assertEqual(
                        {t.name for t in tools.tools},
                        {"list_functions", "check_examples"},
                    )
                    result = await client.call_tool(
                        "check_examples",
                        {"source": "def f(x): return x+1", "requirements": "f(3) -> 5"},
                    )
                    self.assertFalse(result.isError)
                    self.assertIn("fail", str(result.content))

        asyncio.run(asyncio.wait_for(roundtrip(), timeout=60))

    @unittest.skipUnless(
        (ROOT / ".ai/ollama.exe").exists(), "Requires portable AI runtime"
    )
    def test_live_agent(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "demo.py"
            path.write_text(
                "def total(price, quantity):\n    return price + quantity\n"
            )
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "bugretrace",
                    "agent",
                    str(path),
                    "-r",
                    "examples/prose.txt",
                    "--function",
                    "total",
                    "--stream",
                ],
                capture_output=True,
                text=True,
                errors="replace",
                cwd=ROOT,
                timeout=160,
            )
            self.assertEqual(result.returncode, 1, result.stderr + result.stdout)
            report = json.loads((path.parent / ".bugretrace/agent.json").read_text())
            self.assertTrue(report["verified"])
            self.assertIn(
                "total(12, 3) returned 15. Expected 36.", report["commentary"]
            )
            self.assertNotIn("returned 36", report["commentary"])
            self.assertIn(["total", [12, 3], 36], report["rows"])
            self.assertGreater(report["usage"]["completion"], 0)
            self.assertIn("price + quantity", path.read_text())

    @unittest.skipUnless(
        (ROOT / ".ai/ollama.exe").exists(), "Requires portable AI runtime"
    )
    def test_ai_expression(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "testfn.py").write_text("def add_two(x):\n    return x + 1\n")
            (folder / "requirements.md").write_text("add_two(3) -> 5\nadd_two(6) -> 8")
            result = subprocess.run(
                [sys.executable, "-m", "bugretrace", "debug", tmp, "--model", "local"],
                cwd=ROOT,
                capture_output=True,
                text=True,
                timeout=120,
            )
            self.assertIn("return x + 2", result.stdout, result.stderr)
