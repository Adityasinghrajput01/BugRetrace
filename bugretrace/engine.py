"""Evaluate a restricted Python subset without importing the target."""

import ast
import operator as op
import re

from .spec import ask

OPS = {
    ast.Add: op.add,
    ast.Sub: op.sub,
    ast.Mult: op.mul,
    ast.Div: op.truediv,
    ast.FloorDiv: op.floordiv,
    ast.Mod: op.mod,
    ast.Gt: op.gt,
    ast.Lt: op.lt,
    ast.GtE: op.ge,
    ast.LtE: op.le,
    ast.Eq: op.eq,
    ast.NotEq: op.ne,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
}
FUNCS = {
    "len": len,
    "abs": abs,
    "round": round,
    "min": min,
    "max": max,
    "sum": sum,
    "sorted": sorted,
    "all": all,
    "any": any,
}


class Unsupported(Exception):
    pass


def expr(node, env):
    def ev(n):
        return expr(n, env)

    if isinstance(node, ast.Constant):
        if type(node.value) in (int, float, str, bool, type(None)):
            return node.value
    if isinstance(node, ast.Name):
        if node.id not in env:
            raise Unsupported("Unknown variable " + node.id)
        return env[node.id]
    if isinstance(node, ast.List):
        return [ev(x) for x in node.elts]
    if isinstance(node, ast.Dict) and None not in node.keys:
        return {ev(k): ev(v) for k, v in zip(node.keys, node.values)}
    if isinstance(node, ast.Subscript):
        return ev(node.value)[ev(node.slice)]
    if isinstance(node, ast.IfExp):
        return ev(node.body if ev(node.test) else node.orelse)
    if isinstance(node, ast.UnaryOp):
        fn = {ast.Not: op.not_, ast.USub: op.neg, ast.UAdd: op.pos}.get(type(node.op))
        if fn:
            return fn(ev(node.operand))
    if isinstance(node, ast.BoolOp):
        for part in node.values:
            v = ev(part)
            if bool(v) == isinstance(node.op, ast.Or):
                break
        return v
    if isinstance(node, ast.Compare):
        left = ev(node.left)
        for kind, right in zip(node.ops, node.comparators):
            fn = OPS.get(type(kind))
            if not fn:
                raise Unsupported("Unsupported comparison")
            value = ev(right)
            if not fn(left, value):
                return False
            left = value
        return True
    if isinstance(node, ast.BinOp) and type(node.op) in OPS:
        a, b = ev(node.left), ev(node.right)
        if not all(isinstance(x, (float, int)) for x in (a, b)):
            raise Unsupported("Only numeric arithmetic supported")
        if any(isinstance(x, int) and x.bit_length() > 1024 for x in (a, b)):
            raise Unsupported("Number too large")
        return OPS[type(node.op)](a, b)
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and not node.keywords
    ):
        name = node.func.id
        if name in FUNCS and name not in env:
            return FUNCS[name](*(ev(x) for x in node.args))
    raise Unsupported(type(node).__name__)


def run(fn, args, trace):
    a = fn.args
    params = a.posonlyargs + a.args
    if (
        fn.decorator_list
        or a.kwonlyargs
        or a.vararg
        or a.kwarg
        or len(params) != len(args)
    ):
        raise Unsupported("Use an undecorated function with all positional inputs")
    env = {p.arg: x for p, x in zip(params, args)}
    pending = fn.body[:]
    while pending:
        stmt = pending.pop(0)
        trace.append(stmt.lineno)
        if isinstance(stmt, ast.Return):
            return expr(stmt.value, env) if stmt.value else None
        if isinstance(stmt, ast.If):
            pending[:0] = stmt.body if expr(stmt.test, env) else stmt.orelse
        elif (
            isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Name)
        ):
            env[stmt.targets[0].id] = expr(stmt.value, env)
        elif isinstance(stmt, ast.Pass) or (
            isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant)
        ):
            continue
        else:
            raise Unsupported(type(stmt).__name__)


def check(fn, rows):
    results = []
    for name, args, want in rows:
        trace = []
        try:
            got = run(fn, args, trace)
            ok = got == want and isinstance(got, bool) == isinstance(want, bool)
            status = "pass" if ok else "fail"
        except Unsupported as e:
            status, got = "blocked", str(e)
        except (ArithmeticError, LookupError, TypeError, ValueError) as e:
            status, got = "fail", f"{type(e).__name__}: {e}"
        results.append(
            dict(
                name=name,
                args=args,
                expected=want,
                actual=got,
                status=status,
                lines=trace,
            )
        )
    return results


SWAPS = {
    ">": [">=", "<"],
    "<": ["<=", ">"],
    ">=": [">", "<="],
    "<=": ["<", ">="],
    "==": ["!="],
    "!=": ["=="],
    "+": ["-", "*", "/"],
    "-": ["+", "*"],
    "*": ["/", "+"],
    "/": ["*", "//"],
    "//": ["/"],
}


def repair(source, fn, rows, results, model):
    lines = source.splitlines(keepends=True)
    touched = {i for r in results if r["status"] == "fail" for i in r["lines"]}

    def candidates():
        for i in sorted(touched):
            old = lines[i - 1]
            for m in re.finditer(r">=|<=|==|!=|//|[+*/<>-]", old.split("#")[0]):
                for alt in SWAPS[m.group()]:
                    yield i, old[: m.start()] + alt + old[m.end() :]
        if model:
            for i in sorted(touched):
                old = lines[i - 1]
                if not old.lstrip().startswith("return "):
                    continue
                reply = ask(
                    model,
                    "Correct the Python return expression to satisfy every example. "
                    "Return JSON with expression only, without the word return. "
                    'For example if x+3 gives 8 for x=5 but 9 is expected, output {"expression":"x + 4"}.',
                    dict(function=ast.get_source_segment(source, fn), examples=rows),
                )
                value = reply.get("expression")
                if (
                    not isinstance(value, str)
                    or len(value) > 250
                    or len(value.splitlines()) != 1
                ):
                    return
                try:
                    node = ast.parse(value.strip().removeprefix("return "), mode="eval")
                except SyntaxError:
                    return
                if any(
                    isinstance(
                        n,
                        (
                            ast.Call,
                            ast.Attribute,
                            ast.Lambda,
                            ast.NamedExpr,
                            ast.comprehension,
                        ),
                    )
                    for n in ast.walk(node)
                ):
                    return
                yield (
                    i,
                    old[: old.index("return ")]
                    + "return "
                    + ast.unparse(node)
                    + old[len(old.rstrip("\r\n")) :],
                )
                break

    for attempt, (i, new) in enumerate(candidates()):
        if attempt >= 80:
            break
        candidate = lines[:]
        candidate[i - 1] = new
        try:
            tree = ast.parse("".join(candidate))
            changed = next(
                x
                for x in tree.body
                if isinstance(x, ast.FunctionDef) and x.name == fn.name
            )
            if all(r["status"] == "pass" for r in check(changed, rows)):
                return dict(
                    line=i,
                    before=lines[i - 1].rstrip("\r\n"),
                    after=new.rstrip("\r\n"),
                    verified=len(rows),
                )
        except (SyntaxError, StopIteration, ValueError):
            continue
