# BugRetrace

Python CLI for finding behavior mismatches between a requirements document and Python functions. Run small checks offline, ask a local model to infer examples, and review edits before changing files. Start with [the interview walkthrough](https://github.com/Adityasinghrajput01/BugRetrace/blob/main/RECRUITER.md) for the architecture, design decisions and demo.

## GitHub checks on every push and pull request

Install BugRetrace 0.4.0 on Python 3.10 or newer.

    python -m pip install --upgrade bugretrace
    brt github check path/to/project
    brt github init path/to/project

The first command previews the BugRetrace report. The second creates .github/workflows/bugretrace.yml and, for other repositories, .github/bugretrace_check.py and .github/bugretrace_ai.py. Review, commit and push those files. Repeating setup leaves matching files alone and refuses to overwrite different ones.

The Python review job scans Python source, annotates findings with suggested corrections and adds an Actions summary. A separate Ruff step flags undefined names and common mistakes. The deterministic review uses read-only permissions and requires no model or database. In other repositories the generated job installs the pinned 0.4.0 evaluator without dependencies. GitHub runner usage still depends on the account plan.

Add a root requirements.md with one explicit rule per line, for example `total(12, 3) -> 36`. Use headings for comments. Without this file the review reports static coverage only. Unresolved rules or blocked examples fail the review. The default scanner skips hidden directories, environments and build outputs. No automatic source edits or PR comments are made. Keep running project-specific tests separately. To enforce checks before merging, require Python review in a branch ruleset. This configuration does not change repository protections.

### LLM recommendations

A separate GitHub job runs Qwen2.5-Coder 1.5B in Ollama on the runner. It downloads the model and container during the job. This uses runner time and network bandwidth. No paid inference API, token or vector service is required. The model receives Python snippets locally on the runner. Unverified model suggestions appear in the job summary. Only detected Python patterns produce inline warnings, so avoid committing sensitive source or data.

The reviewer compares the push or pull request base with HEAD. Every added or removed line in tracked .py files enters the review, including imports, module-level changes, deleted files and syntax-invalid code. Current and removed lines are reviewed separately with nearby context. Long lines are split across batches. Each batch can produce up to two suggestions. There is no file size or batch count cap. First pushes and manual runs without a base review all tracked Python files. Large changes increase runtime. A failed batch is retried once and persistent failures make the review incomplete. The GitHub job has a six-hour timeout. The LLM looks for behavioral issues such as incorrect success responses, state changes after errors, async ordering and cleanup. It must cite a unique changed line. Each accepted suggestion includes a failure scenario, a possible correction and a test idea. A Python AST check independently flags ignored broad exceptions.

AI suggestions can be wrong. They are advisory, do not modify files and do not fail the job. A runtime or model failure marks the AI job incomplete. Static checks and unit tests remain independent. Existing customized workflows are never overwritten by init. Compare the generated files in a fresh repository when migrating.

    brt github review .
    brt github review . --base COMMIT_HASH --model qwen2.5-coder:1.5b

Run from the repository root. The first command uses the portable Windows model in this checkout and reads tracked files. The second uses your running Ollama instance with a locally installed model and compares committed changes against a Git hash.

## Install from GitHub

Download the [latest wheel](https://github.com/Adityasinghrajput01/BugRetrace/releases/latest) and install it in a Python 3.10+ environment, or clone this repository and run the following commands from its root.

    python -m pip install .
    brt debug examples

The demo intentionally fails. For the AI workflow, install Ollama separately, start it, and run the following commands.

    ollama pull all-minilm
    ollama pull qwen2.5-coder:0.5b
    brt agent examples/pricing.py -r examples/prose.txt --function total --model qwen2.5-coder:0.5b --stream

## Windows checkout with optional portable models

Open PowerShell in the debugger folder. Run the following commands individually. A failed test in the demo is expected.

    $env:Path = "$PWD;$env:Path"
    brt --version
    brt test examples
    brt debug examples
    brt explain examples
    brt agent examples/pricing.py -r examples/prose.txt --function total --stream
    brt evaluate

Both brt and bugretrace use the project environment. Without the PATH change run .\brt.cmd or .\.venv\Scripts\python.exe -m bugretrace from this directory. The two Windows launchers only start Python. All application logic and examples use Python.

Try an edit on a fresh copy of the demo so the original stays available for tests.

    Copy-Item examples demo -Recurse
    brt init demo
    brt fix demo
    brt test demo --trusted
    brt watch demo

Choose y to apply displayed edits. The original bytes are saved under demo/.bugretrace/backups. To undo, copy the matching backup over the changed file. Stop watch with Ctrl+C.

## Use a real project

Run brt init in its folder. This preserves any existing requirements.md. Use one example per line, or provide another file with -r. The default search order is requirements.md, requirements.docx, requirements.pdf. Text PDFs require pypdf. Use a separate argument for .txt. Scanned images require OCR elsewhere.

    qualifies(amount) is true for amounts of 1000 or more.
    total(12, 3) -> 36
    total(5, 0) -> 0
    classify([2, 3]) -> "positive"

Threshold rules use an integer and generate three examples around the boundary. Other forms include at least, at most, above and below. Use JSON data and positional inputs. Pick a single file if a function name occurs more than once. For prose give the function name, inputs and expected output on each line. Check inferred examples before trusting them.

    brt debug src/pricing.py -r store.docx --model local --export reviewed.md
    brt test src/pricing.py -r reviewed.md --json
    brt fix src/pricing.py -r reviewed.md
    brt test . --suite
    brt mcp

Export creates a new example file. Test, debug, watch and fix write the latest report to .bugretrace/report.json. Explain reads that report. The agent writes a separate .bugretrace/agent.json and never edits source files. Ignore .bugretrace/ in Git. Reports and backups contain project data and Desktop may sync via OneDrive.

## Agent options

The optional .ai folder is excluded from GitHub and the wheel. The original local development copy contains the Windows Ollama CPU runtime, all-minilm for embeddings and Qwen2.5-Coder 0.5B for generation. The CLI opens a temporary loopback endpoint on demand. No account is needed. For your own Ollama server use --model NAME with all-minilm available on that server. Standard test and debug omit AI unless you set --model.

The agent indexes up to 200 non-heading lines of 600 characters each. --top-k selects 1 to 12 nearest requirements, default 5. Only retrieved lines naming the selected function enter the plan. Use test for exhaustive explicit examples. Up to twelve prose lines are processed per run. --temperature controls the final explanation from 0 to 1. Structured test generation stays at zero. --stream prints the model-selected opening as matching fragments arrive. Python fills in the measured examples. Unsupported prose cannot enter the summary.

## Reliability boundaries

The default evaluator reads the AST without importing the target. It handles undecorated top-level functions with positional inputs, assignments, if statements, comparisons, numeric arithmetic, lists, dictionaries and selected built-ins. It flags unsupported operations as blocked. This is a limited interpreter and does not reproduce all Python semantics. Static checks also cover syntax, mutable defaults and literal zero divisors.

Only for trusted projects, --trusted imports modules in subprocesses for real Python execution with JSON inputs and outputs. --suite runs unittest discovery. They have timeouts but no sandbox. Imports, fixtures and tests can have side effects with your account permissions. Neither option is needed for the agent. Review any generated change before execution. The default evaluator is also not a security boundary.

Exit codes are 0 for passing checks, 1 for findings, and 2 for incomplete checks or errors. A clean static scan without tests is incomplete. Agent findings describe the original function even after a verified suggestion. Model explanations are advisory.

## Development and distribution

Use Python 3.10 or newer. From a clean checkout run python -m pip install ".[pdf]" inside a virtual environment. Run python -m unittest discover -v and brt --version. The wheel includes the Python package and both command entry points. Models, sample projects and the portable runtime stay outside the wheel. For a separate installation configure Ollama with all-minilm and a generation model, then supply its name. The bundled benchmark uses the local Windows setup. The CI workflow runs Python tests on Linux and skips portable model integration tests when the runtime is absent. The GitHub release assets contain wheels only.
