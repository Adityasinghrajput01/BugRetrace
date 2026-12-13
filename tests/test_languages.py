import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Languages(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for item in (ROOT/"samples").iterdir():
            if item.is_file():
                shutil.copy(item,self.root)

    def run_cli(self,*args,code=0):
        proc = subprocess.run([sys.executable,"-m","bugretrace",args[0],str(self.root),*args[1:]],
                              cwd=ROOT,input="y\n",capture_output=True,text=True,timeout=90)
        self.assertEqual(proc.returncode,code,proc.stderr+proc.stdout)
        return proc.stdout

    def test_three_languages(self):
        data = json.loads(self.run_cli("test","--json",code=1))
        self.assertEqual(len(data["patches"]),3)
        self.assertEqual(len(data["tests"]),7)
        self.assertIn("7 pass",self.run_cli("fix"))
        self.assertIn("7 pass",self.run_cli("watch","--once"))

    @unittest.skipUnless(all(shutil.which(x) for x in ("node","javac","java")),"Requires JDK and Node")
    def test_native(self):
        self.assertIn("5 fail",self.run_cli("debug","--trusted",code=1))
        self.run_cli("fix")
        self.assertIn("7 pass",self.run_cli("test","--trusted"))

    @unittest.skipUnless((ROOT/".ai/ollama.exe").exists(),"Portable Ollama unavailable")
    def test_local_prose(self):
        result = self.run_cli("debug","--model","local","-r",str(self.root/"prose.txt"),code=1)
        self.assertIn("subtotal(12, 3)",result)
        self.assertIn("expected 36",result)

    @unittest.skipUnless((ROOT/".ai/ollama.exe").exists(),"Portable Ollama unavailable")
    def test_ai_repair(self):
        (self.root/"demo.py").write_text("def add_two(x):\n    return x + 1\n")
        (self.root/"requirements.md").write_text("add_two(3) -> 5\nadd_two(6) -> 8")
        self.assertIn("return x + 2",self.run_cli("fix","--model","local"))
        self.assertIn("2 pass",self.run_cli("test","--trusted"))
