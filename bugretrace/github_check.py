"""Read-only checks shared by the CLI and generated GitHub workflow."""

import html
import os
import re
import sys
from pathlib import Path
from types import SimpleNamespace

from bugretrace.cli import files, scan


def escape(text, prop=False):
    value = str(text).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    return value.replace(":", "%3A").replace(",", "%2C") if prop else value


def inspect(root):
    paths = list(files(root))
    if not paths:
        raise ValueError("No Python files found. Check the repository layout.")
    doc = root / "requirements.md"
    if doc.is_symlink():
        raise ValueError("Use a regular requirements.md file.")
    args = SimpleNamespace(model=None, trusted=False)
    report, _, _ = scan(args, paths, doc if doc.is_file() else None)
    findings = []
    for msg in report["issues"] + report["warnings"]:
        match = re.match(r"^(.+):(\d+) (.*)$", msg, re.S)
        if match:
            file, line, message = match.groups()
            if msg in report["issues"]:
                message += ". Correct the Python syntax and rerun the checks."
            findings.append(
                (Path(file).relative_to(root).as_posix(), int(line), message)
            )
        else:
            findings.append((None, 1, msg))
    for rule in report["unresolved"]:
        findings.append(
            (
                "requirements.md",
                1,
                f"Use a concrete function(input) -> expected example for {rule!r}.",
            )
        )
    patches = {p["function"]: p for p in report["patches"]}
    for case in report["tests"]:
        if case["status"] == "pass":
            continue
        patch = patches.get(case["name"])
        line = (case["lines"] or [1])[-1]
        message = f"{case['name']}({', '.join(map(repr, case['args']))})"
        if case["status"] == "blocked":
            message += f" could not be checked ({case['actual']}). Add a unit test for this case."
        else:
            message += f" expected {case['expected']!r}, got {case['actual']!r}."
            if patch:
                line = patch["line"]
                message += f" Try {patch['after'].strip()!r}. Passed {patch['verified']} evaluator examples. Review before applying."
            else:
                message += " Reproduce this input and review the return value."
        findings.append(
            (Path(case["file"]).relative_to(root).as_posix(), line, message)
        )
    if doc.is_file() and not report["tests"] and not findings:
        findings.append(
            (
                "requirements.md",
                1,
                "No runnable examples. Add function(input) -> expected cases.",
            )
        )
    return report, findings


def review_status(findings, examples):
    if findings:
        return "Needs attention"
    if examples:
        return "Configured checks passed"
    return "Static checks passed"


def run(root):
    try:
        report, findings = inspect(root)
        tests = report["tests"]
        passed = sum(t["status"] == "pass" for t in tests)
        coverage = (
            f"{passed}/{len(tests)} examples passed"
            if tests
            else "Static checks only. No runnable examples."
        )
        status = review_status(len(findings), len(tests))
        summary = f"{status} | {report['files']} Python files | {coverage} | {len(findings)} findings"
    except Exception as exc:
        summary = "Incomplete scan"
        findings = [(None, 1, f"{type(exc).__name__}: {exc}")]
    print(summary)
    content = ["## BugRetrace", summary, ""]
    for file, line, message in findings[:50]:
        location = f"{file}:{line} " if file else ""
        message = message[:1200]
        if os.environ.get("GITHUB_ACTIONS") == "true":
            props = f"file={escape(file, True)},line={line}," if file else ""
            print(f"::error {props}title=BugRetrace::{escape(message)}")
        else:
            print(location + message)
        content.append("<pre>" + html.escape(location + message) + "</pre>")
    if len(findings) > 50:
        content.append("Showing the first 50 findings.")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as target:
            target.write("\n".join(content) + "\n")
    return int(bool(findings))


if __name__ == "__main__":
    sys.exit(run(Path.cwd()))
