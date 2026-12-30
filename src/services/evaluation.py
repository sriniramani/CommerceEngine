"""Evaluation for the call-center app. Traces go in ``evals.db`` beside the call database."""

from __future__ import annotations

import threading
from pathlib import Path

from evals.online import Evaluator
from evals.store import EvalStore

_evaluators: dict[str, Evaluator] = {}
_lock = threading.Lock()


def evaluator_for(engine) -> Evaluator:
    """One per database. ``app.py`` starts its worker. Without a worker, traces wait."""
    path = str(Path(engine.url.database or "data/calls.db").with_name("evals.db"))
    with _lock:
        if path not in _evaluators:
            _evaluators[path] = Evaluator(EvalStore(Path(path)))
        return _evaluators[path]


def evaluation_markdown(engine) -> str:
    s = evaluator_for(engine).summary()
    lines = [f"## Evaluation, last {s['days']} days\n", "| Evaluator | Passed |", "|---|---|"]
    for r in s["evaluators"]:
        rate = "No answers" if r["rate"] is None else f"{r['passed']} of {r['graded']}"
        lines.append(f"| {r['evaluator'].replace('_', ' ').capitalize()} | {rate} |")
    if not s["evaluators"]:
        lines.append("| No calls graded yet | |")
    if row := s["runs"].get("analyze_call"):
        cost = "not known" if row["cost_usd"] is None else f"${row['cost_usd']:.4f}"
        lines.append(
            f"\nLast {row['runs']} calls: P50 {row['p50_ms'] / 1000:.1f} s, "
            f"P95 {row['p95_ms'] / 1000:.1f} s, {row['tokens']} tokens, estimated cost {cost}."
        )
    lines += [f"\n**Alert:** {a['message']}" for a in s["alerts"]]
    if s["open_reviews"]:
        lines.append(f"\n**Calls to review: {s['open_reviews']}.** Run `python -m evals review`.")
    return "\n".join(lines)
