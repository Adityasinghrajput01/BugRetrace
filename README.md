# BugRetrace

Python CLI for finding behavior mismatches between a requirements document and Python functions. Run small checks offline, ask a local model to infer examples, and review edits before changing files. Start with [the interview walkthrough](RECRUITER.md) for the architecture, design decisions and demo.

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
