"""Small deterministic fixtures. The retrieval benchmark needs local MiniLM."""

import ast
import json

from . import engine, retrieval
from .local import server

FIXTURES = [
    (
        "x > 10",
        "x >= 10",
        [(9, False), (10, True), (11, True)],
        [(8, False), (12, True)],
    ),
    ("x + 3", "x * 3", [(1, 3), (2, 6)], [(0, 0), (5, 15)]),
    ("x * 2", "x + 2", [(1, 3), (4, 6)], [(7, 9), (-1, 1)]),
    ("x <= 4", "x < 4", [(4, False), (3, True)], [(2, True), (5, False)]),
]


def repairs():
    detected = fixed = false_alarms = 0
    for faulty, correct, train, holdout in FIXTURES:

        def code(expr):
            return "def f(x):\n    return " + expr

        def cases(pairs):
            return [["f", [x], expected] for x, expected in pairs]

        rows = cases(train)
        original = ast.parse(code(faulty)).body[0]
        result = engine.check(original, rows)
        detected += any(r["status"] == "fail" for r in result)
        false_alarms += any(
            r["status"] != "pass"
            for r in engine.check(ast.parse(code(correct)).body[0], rows)
        )
        edit = engine.repair(code(faulty), original, rows, result, None)
        if edit:
            changed = ast.parse("def f(x):\n" + edit["after"]).body[0]
            fixed += all(
                r["status"] == "pass" for r in engine.check(changed, cases(holdout))
            )
    return dict(
        faulty_functions=len(FIXTURES),
        correct_functions=len(FIXTURES),
        detected=detected,
        held_out_repairs=fixed,
        false_alarms=false_alarms,
    )


def benchmark():
    queries = [
        "Minimum order for free delivery",
        "Compute the shopping cart amount",
        "When do loyalty points expire?",
        "Number of password attempts",
    ]
    rules = [
        "Free shipping starts at 500 rupees.",
        "Cart total equals price times quantity.",
        "Reward points expire after a year.",
        "Login permits three password attempts.",
    ]
    with server("local") as (url, _):
        vectors = retrieval.embed(url, rules + queries)
    db = retrieval.Index(len(vectors[0]))
    try:
        db.add("shop", list(enumerate(rules, 1)), vectors[:4])
        db.add("other", [(99, "private")], [vectors[4]])
        ranks = []
        for i, vec in enumerate(vectors[4:], 1):
            order = [r["line"] for r in db.search("shop", vec, 5)]
            if 99 in order:
                raise ValueError("Project isolation failed")
            ranks.append(order.index(i) + 1)
    finally:
        db.close()
    metrics = repairs()
    print(
        json.dumps(
            dict(
                retrieval_queries=4,
                top_1=ranks.count(1) / 4,
                mean_reciprocal_rank=sum(1 / r for r in ranks) / 4,
                ranks=ranks,
                project_filter="passed",
                **metrics,
            ),
            indent=2,
        )
    )
    return int(
        metrics["held_out_repairs"] != len(FIXTURES)
        or metrics["false_alarms"] > 0
        or ranks.count(1) < 3
    )
