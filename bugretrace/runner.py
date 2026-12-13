"""Opt-in execution in a separate process. Only for trusted local projects."""

import importlib.util
import json
import sys
import traceback
from pathlib import Path


def execute(path, rows):
    sys.path.insert(0, str(path.parent))
    module_spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(module_spec)
    sys.modules[path.stem] = module
    module_spec.loader.exec_module(module)
    results = []
    for name, args, expected in rows:
        lines = []
        try:
            actual = getattr(module, name)(*json.loads(json.dumps(args)))
            actual = json.loads(json.dumps(actual, allow_nan=False))
            ok = actual == expected and isinstance(actual, bool) == isinstance(
                expected, bool
            )
        except Exception as exc:
            actual = f"{type(exc).__name__}: {exc}"
            lines = [
                f.lineno
                for f in traceback.extract_tb(exc.__traceback__)
                if f.filename == str(path)
            ]
            ok = False
        results.append(
            dict(
                name=name,
                args=args,
                expected=expected,
                actual=actual,
                lines=lines,
                status="pass" if ok else "fail",
            )
        )
    return results


if __name__ == "__main__":
    path = Path(sys.argv[1])
    cases = json.load(sys.stdin)
    result = execute(path, cases)
    Path(sys.argv[2]).write_text(json.dumps(result), encoding="utf-8")
