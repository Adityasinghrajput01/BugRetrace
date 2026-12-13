"""Command-line workflows for BugRetrace."""

import argparse
import ast
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import engine, spec

IGNORE = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    "build",
    "dist",
    ".bugretrace",
    "site-packages",
}
TEMPLATE = """# One example per line. Replace these comments with your rules.
# qualifies(amount) is true for amounts of 1000 or more.
# total(12, 3) -> 36
"""


def files(target):
    if target.is_file():
        if target.suffix != ".py":
            raise ValueError("Choose a Python file or a project directory")
        yield target
        return
    for root, dirs, names in os.walk(target):
        dirs[:] = sorted(
            d
            for d in dirs
            if d not in IGNORE
            and not d.startswith(".")
            and not (Path(root) / d).is_symlink()
            and not getattr(Path(root) / d, "is_junction", lambda: False)()
        )
        for name in sorted(names):
            p = Path(root) / name
            if p.suffix == ".py" and not p.is_symlink():
                yield p


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, delete=False
    ) as f:
        f.write(value)
    os.replace(f.name, path)


def trusted_check(path, rows):
    with tempfile.TemporaryDirectory() as tmp:
        output = Path(tmp) / "result.json"
        worker = Path(__file__).with_name("runner.py")
        proc = subprocess.run(
            [sys.executable, "-B", str(worker), str(path), str(output)],
            input=json.dumps(rows),
            text=True,
            capture_output=True,
            errors="replace",
            timeout=30,
            cwd=path.parent,
        )
        if proc.returncode or not output.exists():
            raise ValueError(f"Cannot execute {path}: {proc.stderr[-1500:]}")
        return json.loads(output.read_text(encoding="utf-8"))


def scan(args, paths, doc, frozen=None):
    sources, funcs, issues, hints = {}, {}, [], []
    for path in paths:
        source = path.read_bytes().decode("utf-8-sig")
        sources[path] = source
        try:
            tree = ast.parse(source)
            compile(tree, str(path), "exec")
        except SyntaxError as e:
            issues.append(f"{path}:{e.lineno} {e.msg}")
            continue
        for fn in tree.body:
            if not isinstance(fn, ast.FunctionDef):
                continue
            funcs.setdefault(fn.name, []).append((path, fn))
            if any(
                isinstance(x, (ast.List, ast.Dict, ast.Set)) for x in fn.args.defaults
            ):
                hints.append(
                    f"{path}:{fn.lineno} Mutable default in {fn.name}. Create a fresh value inside the function."
                )
            for node in ast.walk(fn):
                if (
                    isinstance(node, ast.BinOp)
                    and isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod))
                    and isinstance(node.right, ast.Constant)
                    and node.right.value == 0
                ):
                    hints.append(
                        f"{path}:{node.lineno} Literal zero divisor. Check the denominator."
                    )
    text = spec.read(doc) if doc else ""
    signatures = [
        f"{name}({ast.unparse(fn.args)})"
        for name, entries in funcs.items()
        for _, fn in entries
    ]
    rows, unknown = frozen or spec.cases(text, signatures, args.model)
    tests, patches = [], []
    for name in sorted({r[0] for r in rows}):
        entries = funcs.get(name, [])
        if len(entries) != 1:
            issues.append(
                f"{name}: found {len(entries)} definitions. Choose the exact file or check spelling."
            )
            continue
        path, fn = entries[0]
        subset = [r for r in rows if r[0] == name]
        result = (
            trusted_check(path, subset) if args.trusted else engine.check(fn, subset)
        )
        tests.extend(dict(r, file=str(path)) for r in result)
        if not args.trusted and any(r["status"] == "fail" for r in result):
            patch = engine.repair(sources[path], fn, subset, result, args.model)
            if patch:
                patches.append(dict(patch, file=str(path), function=name))
    report = dict(
        files=len(paths),
        functions=len(signatures),
        tests=tests,
        issues=issues,
        warnings=hints,
        unresolved=unknown,
        patches=patches,
        model=args.model,
        mode="native" if args.trusted else "evaluator",
    )
    return report, sources, (rows, unknown)


def display(report, verbose=False):
    tests = report["tests"]
    print(
        f"\nBugRetrace  /  {report['files']} files  /  {report['functions']} functions"
    )
    print("  Example runner:", report.get("mode", "evaluator"))
    if report["model"]:
        print("AI mode: review inferred expectations before accepting a patch.")
    for key in ("issues", "warnings", "unresolved"):
        for msg in report[key]:
            print(f"  {key.upper()}  {msg}")
    for t in tests:
        if t["status"] == "pass" and not verbose:
            continue
        call = t["name"] + "(" + ", ".join(map(repr, t["args"])) + ")"
        print(
            f"  {t['status'].upper()}  {call}  expected {t['expected']!r}, got {t['actual']!r}"
        )
        print("        " + t["file"] + (f"  lines {t['lines']}" if t["lines"] else ""))
    for p in report["patches"]:
        print(
            f"\n  Suggested edit at {p['file']}:{p['line']}  /  passed {p['verified']} examples in evaluator"
        )
        print("  - " + p["before"] + "\n  + " + p["after"])
        if verbose:
            print(
                f"  In {p['function']}, the original expression produced the mismatch above."
            )
            if any(x in p["before"] + p["after"] for x in (">=", "<=")):
                print("  Check whether the boundary value itself should be included.")
    print(
        "  "
        + "  |  ".join(
            f"{sum(t['status'] == s for t in tests)} {s}"
            for s in ("pass", "fail", "blocked")
        )
    )
    if not tests:
        print(
            "  Static scan only. Add function(input) -> expected examples to requirements.md."
        )


def apply(report, sources, state):
    if not report["patches"]:
        print("No verified edits available.")
        return False
    if input("Apply the displayed edits to your files? [y/N] ").strip().lower() != "y":
        return False
    for path, source in sources.items():
        patches = [p for p in report["patches"] if Path(p["file"]) == path]
        if not patches:
            continue
        original = path.read_bytes()
        if original.decode("utf-8-sig") != source:
            raise ValueError(f"{path} changed during review. Run again.")
        lines = source.splitlines(keepends=True)
        for p in patches:
            i = p["line"] - 1
            lines[i] = p["after"] + lines[i][len(p["before"]) :]
        updated = "".join(lines)
        compile(updated, str(path), "exec")
        backup = state / "backups" / (str(time.time_ns()) + "-" + path.name + ".bak")
        backup.parent.mkdir(parents=True, exist_ok=True)
        backup.write_bytes(original)
        print(f"Backup: {backup}")
        encoding = "utf-8-sig" if original.startswith(b"\xef\xbb\xbf") else "utf-8"
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
            f.write(updated.encode(encoding))
        os.chmod(f.name, path.stat().st_mode)
        os.replace(f.name, path)
    return True


def analyze(args, target, root, doc, state):
    paths = list(files(target))
    if not paths:
        raise ValueError("No Python files found")
    report, sources, frozen = scan(args, paths, doc)
    applied = False
    if args.command == "fix":
        display(report, True)
        if apply(report, sources, state):
            applied = True
            print("Rechecking saved files...")
            report, _, _ = scan(args, paths, doc, frozen)
    if args.suite:
        result = subprocess.run(
            [sys.executable, "-m", "unittest", "discover"],
            cwd=root,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=120,
        )
        report["suite"] = (result.stdout + result.stderr)[-5000:]
        if result.returncode or "Ran 0 tests" in report["suite"]:
            report["issues"].append("unittest failed or found no tests")
        if not args.json:
            print(report["suite"])
    serialized = json.dumps(report, indent=2)
    save(state / "report.json", serialized)
    if args.json:
        print(serialized)
    elif args.command != "fix" or applied:
        display(report, args.command in ("debug", "explain"))
    if args.export:
        if not report["tests"]:
            raise ValueError("No examples available to export")
        output = Path(args.export)
        with output.open("x", encoding="utf-8") as f:
            for t in report["tests"]:
                inputs = ", ".join(json.dumps(v) for v in t["args"])
                f.write(f"{t['name']}({inputs}) -> {json.dumps(t['expected'])}\n")
    if (
        report["issues"]
        or any(t["status"] == "fail" for t in report["tests"])
        or report["warnings"]
    ):
        return 1
    if (
        report["unresolved"]
        or any(t["status"] == "blocked" for t in report["tests"])
        or (not report["tests"] and not args.suite)
    ):
        return 2
    return 0


def main():
    parser = argparse.ArgumentParser(
        prog="bugretrace",
        description="Test Python behavior against documented expectations.",
    )
    parser.add_argument("--version", action="version", version="BugRetrace 0.4.0.dev0")
    commands = parser.add_subparsers(dest="command", required=True)
    github = commands.add_parser("github", help="Configure or run GitHub checks")
    github.add_argument("action", choices=["init", "check", "review"])
    github.add_argument("path", nargs="?", type=Path, default=Path("."))
    agent = commands.add_parser(
        "agent", help="Retrieve project requirements and investigate a Python function"
    )
    agent.add_argument("path", type=Path)
    agent.add_argument("--function", required=True)
    agent.add_argument("-r", "--requirements", required=True, type=Path)
    agent.add_argument("--model", default="local")
    agent.add_argument("--stream", action="store_true")
    agent.add_argument("--temperature", type=float, default=0.0)
    agent.add_argument("--top-k", type=int, default=5)
    github.add_argument("--base", help="Commit hash to compare against HEAD")
    github.add_argument("--model", default="local", help="Ollama model for github review")
    commands.add_parser("evaluate", help="Run the local benchmark")
    commands.add_parser("mcp", help="Serve read-only Python tools over stdio")
    for name, desc in [
        ("init", "Create a requirements template"),
        ("test", "Check requirements and syntax"),
        ("debug", "Show execution paths and repairs"),
        ("fix", "Review and confirm verified changes"),
        ("watch", "Recheck on file changes"),
        ("explain", "Explain the last report"),
    ]:
        p = commands.add_parser(name, help=desc)
        p.add_argument("path", nargs="?", default=".")
        if name not in ("init", "explain"):
            p.add_argument("-r", "--requirements", type=Path)
            p.add_argument(
                "--model",
                help="Use local for the bundled model or an Ollama model name",
            )
            if name != "fix":
                p.add_argument("--json", action="store_true")
                p.add_argument(
                    "--trusted",
                    action="store_true",
                    help="Execute examples in Python without isolation. Trusted code only.",
                )
                p.add_argument(
                    "--suite",
                    action="store_true",
                    help="Execute trusted unittest code locally, without isolation",
                )
            if name in ("test", "debug"):
                p.add_argument(
                    "--export", help="Save reusable regression examples to a new file"
                )
            if name == "watch":
                p.add_argument("--once", action="store_true")
    parser.set_defaults(trusted=False, json=False, suite=False, export=None)
    args = parser.parse_args()
    try:
        if args.command == "github":
            from .github import main as github_main

            return github_main(args)
        if args.command == "mcp":
            from .tools import app

            app.run(transport="stdio")
            return 0
        if args.command == "evaluate":
            from .evaluation import benchmark

            return benchmark()
        if args.command == "agent":
            from .agent import investigate

            return investigate(args)
        target = Path(args.path).resolve(strict=True)
        root = target if target.is_dir() else target.parent
        state = root / ".bugretrace"
        if state.is_symlink():
            raise ValueError("Refusing redirected report directory")
        if args.command == "init":
            state.mkdir(exist_ok=True)
            path = root / "requirements.md"
            if not path.exists():
                path.write_text(TEMPLATE, encoding="utf-8")
            print(f"Ready. Add rules to {path}, then run bugretrace test .")
            return 0
        if args.command == "explain":
            if not (state / "report.json").exists():
                raise ValueError("Run test or debug first for this directory")
            print("Saved report (rerun test after edits)")
            display(
                json.loads((state / "report.json").read_text(encoding="utf-8")), True
            )
            return 0

        def document():
            return args.requirements or next(
                (
                    root / ("requirements." + x)
                    for x in ("md", "docx", "pdf")
                    if (root / ("requirements." + x)).is_file()
                ),
                None,
            )

        if args.command != "watch" or args.once:
            return analyze(args, target, root, document(), state)
        print(
            "Watching source files and requirements. Ctrl+C stops.",
            file=sys.stderr,
            flush=True,
        )
        last = None
        while True:
            doc = document()
            items = list(files(target)) + ([doc] if doc else [])
            stamp = [(p, p.stat().st_mtime_ns) for p in items if p.exists()]
            if stamp != last:
                analyze(args, target, root, doc, state)
                sys.stdout.flush()
                last = stamp
            time.sleep(0.6)
    except KeyboardInterrupt:
        return 130
    except Exception as e:
        print(f"BugRetrace: {e}", file=sys.stderr)
        return 2
