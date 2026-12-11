#!/usr/bin/env python3
"""Validate the machine-readable ``budget-json`` block in
``docs/BITSTREAM_BUDGET.md`` against three independent sources of truth:

1. ``formula``  - a closed-form arithmetic expression that must equal ``value``;
2. ``pattern``  - a regex that must match the cited ``source`` file (anti-rot
   check for named constants and structural expressions in C++/Python);
3. ``proof``    - a pure function in ``tests/bounds_proof.py`` that must pass.

The check is static: it does not need the compiled CLI.  It exits non-zero when
any entry fails, and optionally writes a JSON report with ``--report``.

Usage:
    python3 tests/doc_constants_check.py
    python3 tests/doc_constants_check.py --report evidence/doc-constants.json
"""

from __future__ import annotations

import argparse
import ast
import importlib.util
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOC_PATH = ROOT / "docs" / "BITSTREAM_BUDGET.md"
BLOCK_RE = re.compile(r"```budget-json\s*\n(.*?)```", re.DOTALL)

# Only arithmetic / bitwise expressions are allowed in ``formula``.
_ALLOWED_NODES = (
    ast.Expression,
    ast.BinOp,
    ast.UnaryOp,
    ast.Constant,
    ast.Add,
    ast.Sub,
    ast.Mult,
    ast.Div,
    ast.FloorDiv,
    ast.Mod,
    ast.LShift,
    ast.RShift,
    ast.USub,
    ast.UAdd,
    ast.Load,
)


def safe_eval_formula(expr: str):
    """Evaluate a numeric formula without any name/attribute access."""
    tree = ast.parse(expr, mode="eval")
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED_NODES):
            raise ValueError(f"disallowed expression node: {type(node).__name__}")
    return eval(compile(tree, "<budget-formula>", "eval"), {"__builtins__": {}}, {})


def load_block() -> dict:
    if not DOC_PATH.exists():
        raise SystemExit(f"missing doc: {DOC_PATH}")
    text = DOC_PATH.read_text(encoding="utf-8")
    match = BLOCK_RE.search(text)
    if not match:
        raise SystemExit("no ```budget-json block found in docs/BITSTREAM_BUDGET.md")
    try:
        data = json.loads(match.group(1))
    except json.JSONDecodeError as exc:
        raise SystemExit(f"budget-json block is not valid JSON: {exc}") from exc
    if not isinstance(data.get("entries"), list) or not data["entries"]:
        raise SystemExit("budget-json block has no entries")
    return data


def load_bounds_proof():
    path = ROOT / "tests" / "bounds_proof.py"
    spec = importlib.util.spec_from_file_location("bounds_proof", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def check_entry(entry: dict, proof_module) -> dict:
    eid = entry.get("id", "<unnamed>")
    problems = []

    value = entry.get("value")
    formula = entry.get("formula")
    if formula:
        try:
            got = safe_eval_formula(formula)
            if got != value:
                problems.append(f"formula {formula!r} evaluates to {got!r}, expected {value!r}")
        except Exception as exc:  # noqa: BLE001 - report any eval failure
            problems.append(f"formula {formula!r} failed: {exc}")

    source = entry.get("source")
    pattern = entry.get("pattern")
    if source and pattern:
        rel = source.split(":", 1)[0]
        src_path = ROOT / rel
        if not src_path.exists():
            problems.append(f"source file missing: {rel}")
        else:
            source_text = src_path.read_text(encoding="utf-8", errors="replace")
            try:
                if not re.search(pattern, source_text, re.MULTILINE):
                    problems.append(f"pattern {pattern!r} not found in {source}")
            except re.error as exc:
                problems.append(f"invalid regex {pattern!r}: {exc}")

    proof_name = entry.get("proof")
    if proof_name:
        if proof_module is None:
            problems.append("bounds_proof module unavailable")
        else:
            fn = getattr(proof_module, proof_name, None)
            if not callable(fn):
                problems.append(f"proof function {proof_name!r} missing in bounds_proof.py")
            else:
                try:
                    fn()
                except Exception as exc:  # noqa: BLE001 - surface assertion failures
                    problems.append(f"proof {proof_name}() failed: {type(exc).__name__}: {exc}")

    return {
        "id": eid,
        "ok": not problems,
        "value": value,
        "unit": entry.get("unit"),
        "problems": problems,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, default=None,
                        help="write a JSON result report to this path")
    args = parser.parse_args(argv)

    data = load_block()
    proof_module = None
    if any(e.get("proof") for e in data["entries"]):
        proof_module = load_bounds_proof()

    results = [check_entry(e, proof_module) for e in data["entries"]]
    failures = [r["id"] for r in results if not r["ok"]]

    report = {
        "status": "PASS" if not failures else "FAIL",
        "checked": len(results),
        "failures": failures,
        "base_commit": data.get("base_commit"),
        "entries": results,
    }

    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                               encoding="utf-8")

    print(f"doc_constants_check: {len(results)} entries, "
          f"{'all OK' if not failures else str(len(failures)) + ' FAILED'}")
    for result in results:
        if not result["ok"]:
            print(f"  FAIL {result['id']}:")
            for problem in result["problems"]:
                print(f"         - {problem}")
    if failures:
        print(f"failed entries: {', '.join(failures)}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
