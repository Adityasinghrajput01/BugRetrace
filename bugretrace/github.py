"""Configure a GitHub Actions workflow in a local Git repository."""

import subprocess
from pathlib import Path

from .github_check import run

WORKFLOW = """name: BugRetrace
on: [push, pull_request, workflow_dispatch]
permissions:
  contents: read
jobs:
  review:
    name: Python review
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
      - uses: actions/checkout@v4
        with:
          persist-credentials: false
      - uses: actions/setup-python@v5
        with:
          python-version: "3.13"
      - name: Install lightweight checks
        run: python -m pip install --no-deps ruff==0.11.12{package}
      - name: Check requirements and suggest fixes
        run: {command}
      - name: Check undefined names and common Python mistakes
        if: ${{{{ !cancelled() }}}}
        run: ruff check --no-cache --isolated --select E9,F63,F7,F82 --output-format github .
"""


def configure(path):
    root = Path(
        subprocess.check_output(
            ["git", "-C", str(path), "rev-parse", "--show-toplevel"], text=True
        ).strip()
    ).resolve()
    folder = root / ".github"
    workflow = folder / "workflows" / "bugretrace.yml"
    helper = folder / "bugretrace_check.py"
    for item in (folder, workflow.parent, helper, workflow):
        if item.is_symlink() or item.resolve().is_relative_to(root) is False:
            raise ValueError(f"Refusing redirected path {item}")
    own = (root / "bugretrace/github.py").resolve() == Path(__file__).resolve()
    expected = {
        workflow: WORKFLOW.format(
            package="" if own else " bugretrace==0.3.0",
            command="python -m bugretrace github check"
            if own
            else "python -I .github/bugretrace_check.py",
        )
    }
    if not own:
        expected[helper] = (
            Path(__file__).with_name("github_check.py").read_text(encoding="utf-8-sig")
        )
    for target, text in expected.items():
        if target.exists() and target.read_text(encoding="utf-8-sig") != text:
            raise ValueError(
                f"Existing file differs. Review {target} before configuring."
            )
    workflow.parent.mkdir(parents=True, exist_ok=True)
    for target, text in expected.items():
        if not target.exists():
            with target.open("x", encoding="utf-8", newline="\n") as f:
                f.write(text)
        print(target.relative_to(root))
    print("Workflow ready. Commit and push these files to activate it on GitHub.")
    return 0


def main(args):
    root = args.path.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Select a project directory.")
    return configure(root) if args.action == "init" else run(root)
