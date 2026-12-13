"""A bounded sequence of model calls and deterministic Python tools."""

import ast
import hashlib
import json
import re
import time
import urllib.request
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ConfigDict, Field

from . import engine, retrieval, spec
from .cli import save
from .local import server


class Case(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    function: str = Field(pattern=r"^[A-Za-z_]\w*$")
    args: list = Field(max_length=32)
    expected: object


class State(TypedDict, total=False):
    evidence: list
    rows: list
    results: list
    patch: dict | None
    unresolved: list
    commentary: str
    usage: dict
    verified: bool


def statements(state):
    tests = state["results"]
    failures = [r for r in tests if r["status"] == "fail"]
    blocked = sum(r["status"] == "blocked" for r in tests)
    facts = [
        f"{len(failures)} of {len(tests)} examples failed and {blocked} were blocked."
    ]
    for r in failures[:6]:
        call = r["name"] + "(" + ", ".join(ascii(v) for v in r["args"]) + ")"
        facts.append(
            f"{call} returned {ascii(r['actual'])}. Expected {ascii(r['expected'])}."
        )
    if state.get("verified"):
        facts.append(
            "The proposed edit passed the same examples. Check new inputs before accepting it."
        )
    elif failures:
        facts.append("No edit passed all examples.")
    return facts


def explain(url, model, state, args):
    facts = statements(state)
    options = [facts[0]]
    if len(facts) > 1:
        options.append(facts[-1])
    payload = dict(
        model=model,
        stream=True,
        keep_alive=0,
        system="You are a Python test reviewer. Select a supported opening sentence.",
        prompt="Lead with the most useful summary for the developer. Choose one verbatim. "
        + json.dumps(options),
        format={"type": "string", "enum": options},
        options=dict(num_ctx=4096, num_predict=80, temperature=args.temperature),
    )
    req = urllib.request.Request(
        url + "/api/generate",
        json.dumps(payload).encode(),
        {"Content-Type": "application/json"},
    )
    print("Evidence summary")
    event = {}
    raw = ""
    sent = ""
    with urllib.request.urlopen(req, timeout=120) as resp:
        for line in resp:
            event = json.loads(line)
            if "error" in event:
                raise ValueError(event["error"])
            raw += event.get("response", "")
            prefix = raw.strip().strip('"')
            if (
                args.stream
                and prefix.startswith(sent)
                and any(o.startswith(prefix) for o in options)
            ):
                print(prefix[len(sent) :], end="", flush=True)
                sent = prefix
    # Only complete an authorized statement, even if the model stream is malformed.
    choice = raw.strip().strip('"')
    if choice not in options or not choice.startswith(sent):
        choice = next(o for o in options if o.startswith(sent))
    text = " ".join([choice] + [f for f in facts if f != choice])
    print(text[len(sent) :])
    return dict(
        commentary=text,
        usage=dict(
            prompt=event.get("prompt_eval_count"),
            completion=event.get("eval_count"),
            finish=event.get("done_reason"),
        ),
    )


def investigate(args):
    path = args.path.resolve(strict=True)
    if (
        path.suffix != ".py"
        or not 0 <= args.temperature <= 1
        or not 1 <= args.top_k <= 12
    ):
        raise ValueError("Choose a .py file, temperature 0 to 1 and top-k 1 to 12.")
    source = path.read_text(encoding="utf-8-sig")
    matches = [
        n
        for n in ast.parse(source).body
        if isinstance(n, ast.FunctionDef) and n.name == args.function
    ]
    if len(matches) != 1:
        raise ValueError("Choose a unique top-level Python function.")
    fn = matches[0]
    signature = f"{fn.name}({ast.unparse(fn.args)})"
    rules = retrieval.chunks(spec.read(args.requirements))
    project = hashlib.sha256(str(path.parent).encode()).hexdigest()
    events = []
    with server(args.model) as (url, model):

        def retrieve(state):
            query = signature + " " + (ast.get_docstring(fn) or "")
            vectors = retrieval.embed(url, [query] + [t for _, t in rules])
            index = retrieval.Index(len(vectors[0]))
            try:
                index.add(project, rules, vectors[1:])
                hits = index.search(project, vectors[0], args.top_k)
            finally:
                index.close()
            for hit in hits:
                print(
                    f"  {args.requirements.name}:{hit['line']}  {hit['score']:.3f}  {hit['text']}"
                )
            return {"evidence": hits}

        def plan(state):
            selected = [
                h["text"]
                for h in state["evidence"]
                if re.search(r"\b" + re.escape(fn.name) + r"\b", h["text"], re.I)
            ]
            if not selected:
                raise ValueError(
                    "No retrieved requirement names this function. Increase --top-k or name it explicitly."
                )
            rows, unknown = spec.cases("\n".join(selected), [signature], args.model)
            checked = []
            for name, inputs, want in rows:
                case = Case(function=name, args=inputs, expected=want)
                if case.function != fn.name:
                    raise ValueError("Unexpected function in test plan")
                checked.append([case.function, case.args, case.expected])
            if not checked:
                raise ValueError("No valid cases. Add explicit examples.")
            return dict(rows=checked, unresolved=unknown)

        def test(state):
            results = engine.check(fn, state["rows"])
            for r in results:
                print(
                    f"  {r['status']} {r['name']}{r['args']} expected {r['expected']!r}, got {r['actual']!r}"
                )
            return dict(results=results)

        def repair(state):
            return dict(
                patch=engine.repair(
                    source, fn, state["rows"], state["results"], args.model
                )
            )

        def verify(state):
            patch = state["patch"]
            lines = source.splitlines()
            lines[patch["line"] - 1] = patch["after"]
            changed = next(
                n
                for n in ast.parse("\n".join(lines)).body
                if isinstance(n, ast.FunctionDef) and n.name == fn.name
            )
            passed = all(
                r["status"] == "pass" for r in engine.check(changed, state["rows"])
            )
            if passed:
                print(
                    "  Verified on frozen examples only\n  - "
                    + patch["before"]
                    + "\n  + "
                    + patch["after"]
                )
            return dict(verified=passed, patch=patch if passed else None)

        def report(state):
            return explain(url, model, state, args)

        def traced(tool):
            def call(state):
                start = time.monotonic()
                print(f"[{tool.__name__}]", flush=True)
                out = tool(state)
                events.append(
                    dict(
                        tool=tool.__name__, ms=round((time.monotonic() - start) * 1000)
                    )
                )
                return out

            return call

        graph = StateGraph(State)
        for tool in (retrieve, plan, test, repair, verify, report):
            graph.add_node(tool.__name__, traced(tool))
        graph.add_edge(START, "retrieve")
        graph.add_edge("retrieve", "plan")
        graph.add_edge("plan", "test")
        graph.add_conditional_edges(
            "test",
            lambda s: (
                "repair"
                if any(r["status"] == "fail" for r in s["results"])
                else "report"
            ),
        )
        graph.add_conditional_edges(
            "repair", lambda s: "verify" if s.get("patch") else "report"
        )
        graph.add_edge("verify", "report")
        graph.add_edge("report", END)
        result = graph.compile().invoke({}, config={"recursion_limit": 10})
    result.update(
        trace=events,
        model=args.model,
        temperature=args.temperature,
        signature=signature,
        document=args.requirements.name,
        project=project,
    )
    out = path.parent / ".bugretrace"
    if out.is_symlink():
        raise ValueError("Refusing redirected report directory")
    save(out / "agent.json", json.dumps(result, indent=2))
    print("Explanation token counts", result["usage"], "\nSaved", out / "agent.json")
    if any(r["status"] == "fail" for r in result["results"]):
        return 1
    return (
        2
        if result["unresolved"]
        or any(r["status"] == "blocked" for r in result["results"])
        else 0
    )
