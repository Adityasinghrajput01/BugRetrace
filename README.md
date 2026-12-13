# BugRetrace

A terminal tool for reproducing defects across Python, JavaScript, TypeScript and Java from written requirements. Includes a local checker, optional Ollama integration and a review step for suggested edits. Python 3.10 or newer. No web account or server required for offline checks.

## Try it on Windows

Open PowerShell in the debugger folder. The launchers work immediately. To use both names without a path in this session, run

    $env:Path = "$PWD;$env:Path"
    bugretrace --version
    cd examples
    bugretrace init
    bugretrace test .
    bugretrace debug
    bugretrace explain
    bugretrace fix
    bugretrace watch

The sample starts with four failing examples across two functions. Review the edits. Enter y to modify the sample or n to leave it unchanged. With both fixes, all six examples pass. Stop watch with Ctrl+C. Use brt in place of bugretrace anywhere. From the debugger folder, .\brt.cmd debug examples also works without changing PATH.

## Install in a Python environment

From the folder containing pyproject.toml, run python -m pip install . in the environment where you want the commands. For optional PDF support run python -m pip install ".[pdf]". No public package download is required for the core source launchers.

## Use your own project

Run brt init in the project directory. Edit requirements.md, keeping one example per line. Use JSON data, including lowercase true and false. Headings starting with # are ignored. For example

    qualifies(amount) is true for amounts of 1000 or more.
    total(12, 3) -> 36
    total(0, 3) -> 0
    classify([2, 3]) -> "positive"

The threshold shorthand assumes a single integer input and tests the threshold and both neighbors. Also supported are "f is true at least 3", "at most", "above" and "below". Explicit examples are preferable for detailed rules. Each function name must identify one top-level definition. Select a single file when names collide.

    brt test src/pricing.py -r specs/store.docx
    brt debug . -r rules.txt --export regression.md
    brt test . -r regression.md --json
    brt watch . -r requirements.md
    brt explain .
    brt fix . -r regression.md

init preserves existing requirements. Auto-detection checks requirements.md, requirements.docx and requirements.pdf in that order. Use -r for other paths. Word documents use paragraphs and PDFs need selectable text. Export writes new example files only. Check exported expectations before keeping them as regression tests.

## Optional local AI

This Windows checkout includes a private copy of the Ollama CPU runtime and Qwen2.5-Coder 0.5B in .ai. The portable files are excluded from Git and the wheel. Use --model local to launch it on loopback during inference. No separate server setup is needed in this folder. Example from the debugger folder

    brt debug samples/cart.js -r samples/prose.txt --model local
    brt debug samples
    brt test samples --trusted
    brt fix samples

The last command changes the samples if you approve. Keep an untouched copy to rerun the demo tests. For prose, specify an exact function name, inputs and expected value per line. Up to 12 prose lines are processed per run with one example per line. Unclear requirements can be misinterpreted. Review inferred expectations before using fixes. Always use explicit cases for critical rules.

With Ollama running and a model installed, replace MODEL_NAME with a name from ollama list.

    brt debug . -r product.md --model MODEL_NAME --export proposed.md
    brt fix . -r proposed.md

The model receives unresolved prose and signatures on localhost. Named external models use port 11434. If operator changes cannot solve a failing example it can also receive the affected function and test results to suggest one replacement line. AI output can be incorrect. Review both expectations and code. Offline checks work without Ollama. A model must support JSON output.

## Execution modes and limits

The default mode parses Python without importing your modules. It interprets a subset of undecorated functions with positional arguments, local assignments, conditions, comparisons, simple arithmetic, indexing, lists and selected built-ins. It also reports syntax errors, mutable defaults and literal zero divisors. Unsupported operations are blocked. Static checks cannot certify behavior. The evaluator is not a security sandbox.

A proposed change passes the known examples for that function in the evaluator. It may overfit those examples. Use additional inputs, inspect the diff, and run your full suite after fixing. The fix command asks once before applying the displayed changes, saves original bytes in .bugretrace/backups and checks the saved files again. To undo, copy the corresponding .bak over the original. Keep version control backups.

Only for trusted local projects, these options execute Python on your computer with your current permissions, without a sandbox.

    brt test . --trusted
    brt test . --suite
    brt test . --trusted --suite

--trusted imports individual modules by file path in a subprocess and runs JSON examples using real Python. Package-relative imports may require the project's own test suite. Each function group has a 30-second timeout. This mode does not propose edits. --suite runs unittest discovery with a 120-second timeout. Avoid watch with execution flags on unreviewed changes.

## Automation and development

Use brt test . --json in CI. Exit 0 means the requested checks passed, 1 means findings, 2 means incomplete checks or command errors. Without examples or a suite, a clean static scan returns 2. Reports are in .bugretrace/report.json under the selected directory or file's parent. Reports and backups can contain private data. Ignore .bugretrace/ in Git and check your sync settings.

Run python -m unittest discover -v from the source folder for the CLI tests. The example bugs are intentional. Browser automation and specialized ML metrics require separate tests.


## JavaScript TypeScript and Java

The offline adapter recognizes named functions, simple parenthesized arrow declarations and static Java methods. It checks single-return numeric expressions with addition, subtraction, multiplication and inequalities. This is an approximation. It does not implement native overflow, coercion or a full compiler. Use native verification for real behavior. Unsupported patterns may be missed or blocked.

Use --trusted only on code you trust. JavaScript and TypeScript use Node 24 or newer and require exported functions. TypeScript must use erasable syntax. Java needs a JDK with javac on PATH and a standalone class matching the filename, without a package, with public static methods taking and returning numbers or booleans. Native execution tests the supplied cases without proposing edits. --suite is Python unittest only. For complex projects choose individual files. The bundled AI can extract examples for all four languages. AI return-expression repair is Python only.
