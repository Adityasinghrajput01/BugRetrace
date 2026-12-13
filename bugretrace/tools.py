"""Read-only MCP interface. Accept supplied text, never paths or shell commands."""

import ast

from mcp.server.fastmcp import FastMCP

from . import engine, spec

app = FastMCP("BugRetrace")


@app.tool()
def list_functions(source: str) -> list[str]:
    """List top-level Python function signatures without importing the source."""
    if len(source) > 32000:
        raise ValueError("Provide a snippet up to 32k characters")
    return [
        f"{n.name}({ast.unparse(n.args)})"
        for n in ast.parse(source).body
        if isinstance(n, ast.FunctionDef)
    ]


@app.tool()
def check_examples(source: str, requirements: str) -> dict:
    """Check function(input) -> expected examples using the restricted evaluator."""
    if len(source) > 32000 or len(requirements) > 8000:
        raise ValueError("Provide a shorter snippet or rule list")
    funcs = [n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef)]
    rows, unknown = spec.cases(requirements, [])
    results = []
    for row in rows:
        options = [n for n in funcs if n.name == row[0]]
        if len(options) != 1:
            unknown.append(row[0])
        else:
            results.extend(engine.check(options[0], [row]))
    return dict(tests=results, unresolved=unknown)
