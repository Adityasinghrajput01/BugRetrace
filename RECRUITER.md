# BugRetrace interview walkthrough

## The problem in one minute

A checkout rule promises a discount at 1,000. The Python function checks amount > 1000. It runs without an exception, so a syntax checker misses the bug. BugRetrace turns the rule into tests for 999, 1,000 and 1,001. It shows the failing input, tries a one-character edit on a copy in memory and checks all three expectations again. The developer decides whether to save the change.

The interesting engineering decision is how much authority to give the model. It can infer examples or propose a return expression. Python checks the behavior. The strongest evidence comes from independently written requirements, held-out cases and running trusted tests in the real interpreter.

## Five minute live demo

1. Run `brt debug examples`. Show the two functions and the difference between a boundary error and an arithmetic error. Ask which failing input is the smallest useful regression case.
2. Run `brt agent examples/pricing.py -r examples/prose.txt --function total --stream`. Point out the retrieved lines, test results, suggested edit and model commentary. Open examples/.bugretrace/agent.json to compare the explanation with the recorded evidence.
3. Run `brt evaluate`. Explain the denominator for each metric. A tiny benchmark tests the implementation and cannot establish effectiveness on arbitrary repositories.
4. Copy examples into a fresh demo folder. Run `brt fix demo` and inspect the diff. Approve only after reviewing the examples. Run `brt test demo --trusted` to compare the evaluator with CPython.
5. Show `tests/test_agent.py` for the MCP client and project isolation checks. Run the tests with `.\.venv\Scripts\python.exe -m unittest discover -v`.

## Course concepts mapped to working code

| Topic from the course | Where to look | What to explain |
| --- | --- | --- |
| Setup and first LLM call | local.py and spec.generate | A temporary local Ollama server receives JSON requests. The model returns text constrained by a schema. |
| System role and temperature | agent.explain | The system instruction asks a reviewer to select an opening sentence. Python supplies the allowed statements and inserts the measured values. Only narrative sampling is adjustable. Zero temperature reduces variability without guaranteeing correctness. |
| Tokens and streaming | agent.explain and agent.json | Ollama sends newline-delimited events. The final event reports input and output token counts for the explanation call. These are not the whole workflow cost. |
| Prompt engineering and JSON | spec.cases and engine.repair | Give an example of the expected format. Separate requirement interpretation from repair. Validate the output before use. |
| Pydantic | agent.Case | A strict model checks the function identifier and argument list. Schema correctness alone cannot validate business intent. |
| Prompt chaining | agent.plan, engine.repair and agent.explain | Convert a retrieved rule to examples, use failure evidence for a repair when operator substitutions fail, then explain measured results. Some inputs skip model calls. |
| Tools and ReAct | agent.investigate | A bounded action and observation cycle selects repair only after failure. The available tools and routing are programmed in Python. This is a constrained workflow, not unrestricted model-selected tool use. |
| Chunking and embeddings | retrieval.chunks and retrieval.embed | One rule stays in one chunk with its original line number. MiniLM maps each rule and query into 384 numbers. Splitting multiline rules can lose context. |
| RAG and Qdrant | retrieval.Index and agent.retrieve | Cosine search retrieves top-k rules. A function-name check filters evidence before generation. Low recall can hide bugs. Compare to a full explicit test run. |
| Multi-tenant retrieval | Index.add and Index.search | IDs include a project key. A payload filter restricts retrieval. The database is ephemeral. This illustrates partitioning, without implementing authentication or production tenant isolation. |
| LangGraph and agents | agent.State and investigate | The graph shares typed state between retrieval, planning, testing, repair, verification and reporting. The repair and reporting roles have different inputs. One local model serves these roles. |
| Agent and RAG evaluation | evaluation.py | Measure top-1 and reciprocal rank against labeled queries. Count detections, false alarms and successful repairs on held-out inputs. |
| MCP | tools.py and tests/test_agent.py | Two read-only tools accept snippets over stdio. A client can discover and call them without granting filesystem access to the tools. |
| Observability and guardrails | agent.json, engine.py and cli.apply | Review per-stage durations, retrieved evidence, token usage and restricted AST checks. The fix command needs explicit approval and backs up files. |
| Deployment | pyproject.toml, dist and .github/workflows/test.yml | Python wheels install brt and bugretrace. CI exercises the CLI. Models are separate runtime assets. |

## Interview questions worth practicing

**Why use RAG when a document is small?** For the demo, exhaustive parsing is simpler. Retrieval becomes useful when a project has many unrelated rules and only a few fit the context budget. Compare retrieval against full coverage before adopting it.

**Why is the model not doing the arithmetic?** Code execution provides a repeatable observation. A model may produce plausible arithmetic or repeat a bug in its expected result. Human-authored cases keep the specification independent.

**How would you extend this to independent agents?** Give a planner access to the requirements only, let a repair worker see code and failing cases, and keep a separate verifier with hidden tests. Add per-worker budgets and measure whether the extra calls improve results. The current graph uses specialized stages with one shared model.

**How would you evaluate prompt injection or bad suggestions?** Use harmless adversarial test fixtures such as irrelevant instructions inside documents. Check that the agent never writes files outside its report, use an allowlist of tools and require a reviewer for edits. These controls reduce risk. Untrusted code execution still needs a separate sandbox.

**What could you reuse for the other course mini-projects?** Portfolio Q&A, job matching and playlist search can reuse the retrieval interface with different documents. A restaurant order agent could reuse typed state, conditional transitions and approval before committing an order. These are transfer examples, not features of BugRetrace.

## Scope and attribution

This is a learning map based on the supplied course titles. It does not claim completion of the videos, deployment to production, a public PyPI release or integrations with external chat clients. Discuss the conceptual interview, AI safety and benchmark commentary episodes as background. Keep the demo focused on the Python debugger and its measured behavior.

## Local benchmark results

The recorded brt evaluate run ranked the labeled line first on 4 of 4 retrieval queries. Mean reciprocal rank was 1.0. All four seeded defects were detected. All four proposed patches passed two extra inputs per function. The checker reported zero false alarms on the four correct counterparts. The second project included a deliberately strong match and the filter excluded it.

These are small hand-written fixtures in evaluation.py. They exercise retrieval and the deterministic repair path separately. They do not measure the accuracy of AI-written examples, generated explanations, runtime isolation or real-world repositories. The next experiment would freeze a larger, independently labeled test set before comparing retrieval settings and AI-assisted repairs.
