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


AI_JOB = r"""  ai:
    name: LLM recommendations
    runs-on: ubuntu-latest
    timeout-minutes: 15
    env:
      REVIEW_BASE: ${{ github.event.pull_request.base.sha || github.event.before }}
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
          persist-credentials: false
      - uses: actions/setup-python@v5
        with:
          python-version: "3.13"
      - name: Select Python changes
        id: scope
        run: |
          if [[ -n "$REVIEW_BASE" && ! "$REVIEW_BASE" =~ ^0+$ ]]; then
            if ! git cat-file -e "$REVIEW_BASE^{commit}" 2>/dev/null; then
              echo "Base unavailable. Reviewing a bounded sample of tracked Python files."
              echo 'REVIEW_BASE=' >> "$GITHUB_ENV"
            elif git diff --quiet "$REVIEW_BASE" HEAD -- '*.py'; then
              echo "No Python changes." >> "$GITHUB_STEP_SUMMARY"
              echo 'skip=true' >> "$GITHUB_OUTPUT"
            fi
          fi
      - name: Start local Ollama and load Qwen
        if: steps.scope.outputs.skip != 'true'
        run: |
          docker run --detach --name brt-model --publish 127.0.0.1:11434:11434 ollama/ollama@sha256:2c9595c555fd70a28363489ac03bd5bf9e7c5bdf2890373c3a830ffd7252ce6d
          curl --silent --show-error --fail --retry 10 --retry-connrefused http://127.0.0.1:11434/api/version
          curl --silent --show-error --fail-with-body --max-time 300 http://127.0.0.1:11434/api/pull -d '{"model":"qwen2.5-coder:1.5b","stream":false}'
      - name: Review changed Python behavior
        if: steps.scope.outputs.skip != 'true'
        run: python -I REVIEW_SCRIPT --base "$REVIEW_BASE"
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
    reviewer = folder / "bugretrace_ai.py"
    for item in (folder, workflow.parent, helper, workflow, reviewer):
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
    expected[workflow] += AI_JOB.replace(
        "REVIEW_SCRIPT",
        "bugretrace/llm_review.py" if own else ".github/bugretrace_ai.py",
    )
    if not own:
        expected[reviewer] = (
            Path(__file__).with_name("llm_review.py").read_text(encoding="utf-8-sig")
        )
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
    if args.action == "review":
        from .llm_review import review
        from .local import server

        with server(args.model) as (url, model):
            return review(root, args.base, url, model)
    return configure(root) if args.action == "init" else run(root)
