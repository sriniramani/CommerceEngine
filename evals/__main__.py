"""Command line for evaluation.

python -m evals run                     test cases through every check. Exit 1 blocks a release
python -m evals run --judges on         add the model judges
python -m evals calibrate               measure the judges against the labeled examples
python -m evals add tests.json          keep tests downloaded from the staff screen
python -m evals review                  runs of the call-center app that need a person
python -m evals decide ID real|fine --by NAME
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from evals import checks, judges
from evals.schema import Case, config
from src.tracing import agent_version, to_otlp

DB = Path("data/evals.db")


def _report(results: list[Any], ask: Any) -> dict[str, Any]:
    release = config()["release"]
    graded = [r for c in results for r in c.results]
    rate = sum(c.passed for c in results) / len(results)
    stages: dict[str, list[float]] = {}
    for c in results:
        for t in c.traces:
            stages.setdefault(t.name, []).append(t.root.duration_ms)
    rows, blocked = {}, []
    for name, row in checks.summarize([r for r in graded if r.layer == "judge"]).items():
        trusted, why = judges.trust(name)
        total = row["passed"] + row["failed"] + row["none"]  # no answer counts against the rate
        rows[name] = {**row, "rate": round(row["passed"] / total, 3), "blocks": trusted, "why": why}
        if trusted and rows[name]["rate"] < release["judges_pass_rate"]:
            blocked.append(f"judge {name}: {rows[name]['rate']:.0%} passed")
    if rate < release["checks_pass_rate"]:
        blocked.append(f"exact checks: {sum(not c.passed for c in results)} cases failed")
    return {
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "agent_version": agent_version(),
        "cases": len(results),
        "cases_passed": sum(c.passed for c in results),
        "checks": checks.summarize([r for r in graded if r.layer == "check"]),
        "judges": rows,
        "judge_model": "/".join(judges.judge_model()) if ask else None,
        "speed_ms": {
            n: {"p50": checks.percentile(v, 0.5), "p95": checks.percentile(v, 0.95)}
            for n, v in stages.items()
        },
        "failures": [
            {"case": c.case.id, "why_it_matters": c.case.why, "layer": r.layer,
             "evaluator": r.evaluator, "reason": r.reason}
            for c in results
            for r in c.results if not r.passed
        ] + [{"case": c.case.id, "why_it_matters": c.case.why, "layer": "check",
              "evaluator": "run", "reason": c.error} for c in results if c.error],
        "blocked_by": blocked,
    }  # fmt: skip


def _markdown(r: dict[str, Any]) -> str:
    out = [
        "## Agent evaluation: " + ("release blocked" if r["blocked_by"] else "passed"), "",
        f"{r['cases_passed']} of {r['cases']} test cases passed. "
        f"Agent version `{r['agent_version']}`.", "",
        *([f"{r['simulated_days']} simulated days were played and refereed.", ""]
          if "simulated_days" in r else []),
        "| Exact check | Passed | Failed |", "|---|---|---|",
        *(f"| {n} | {x['passed']} | {x['failed']} |" for n, x in r["checks"].items()), "",
    ]  # fmt: skip
    if r["judges"]:
        out += [f"| Judge ({r['judge_model']}) | Passed | Failed | No answer | Can block |",
                "|---|---|---|---|---|"]  # fmt: skip
        out += [
            f"| {n} | {x['passed']} | {x['failed']} | {x['none']} | "
            f"{'yes' if x['blocks'] else 'no: ' + x['why']} |"
            for n, x in r["judges"].items()
        ]
    else:
        out.append("The model judges did not run.")
    out += ["", "| Run | P50 | P95 |", "|---|---|---|"]
    out += [f"| {n} | {s['p50']:.0f} ms | {s['p95']:.0f} ms |" for n, s in r["speed_ms"].items()]
    if r["failures"]:
        out += ["", "**Failures**", ""]
        out += [f"- `{f['case']}` {f['evaluator']}: {f['reason']}" for f in r["failures"]]
    return "\n".join(out) + "\n"


SIMULATED_DAYS = (1, 2, 3)


def _graph() -> list[str]:
    """Graded questions the supplement graph got wrong. No network is needed."""
    import yaml

    from evals.supplements import graph

    cases = yaml.safe_load(graph.QUESTIONS.read_text(encoding="utf-8"))
    return [f"supplement graph: {c['q']}: {bad[0]}" for c in cases if (bad := graph.score(c)[0])]


def _simulate() -> list[str]:
    """Rules broken in a few simulated days. Each day runs shoppers through the real modules."""
    from src.simulation.day import run

    return [
        f"simulated day {seed}: {r.name}. {r.broken[0]}"
        for seed in SIMULATED_DAYS
        for r in run(seed).rules
        if r.broken
    ]


def _run(a: argparse.Namespace) -> int:
    from evals.harness import load_cases, run_all

    cases = [c for c in load_cases() if not a.only or c.id in a.only.split(",")]
    if not cases:
        print("No test case has that name.", file=sys.stderr)
        return 2
    ask = judges.model_ask() if a.judges == "on" else None
    results = run_all(cases, ask, a.live_model)
    report = _report(results, ask)
    if not a.only:
        report["simulated_days"] = len(SIMULATED_DAYS)
        report["blocked_by"] += _simulate() + _graph()
    if a.report:
        a.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if a.summary:
        with a.summary.open("a", encoding="utf-8") as f:
            f.write(_markdown(report))
    if a.otlp:
        lines = [json.dumps(to_otlp(t)) for c in results for t in c.traces]
        a.otlp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(_markdown(report))
    for reason in report["blocked_by"]:
        print(f"BLOCKED: {reason}", file=sys.stderr)
    return 1 if report["blocked_by"] else 0


def _calibrate(a: argparse.Namespace) -> int:
    started = time.time()
    labels = [x for x in judges.load_labels() if a.judge in ("", x.judge)]
    report = judges.calibrate(judges.model_ask(), labels, a.workers)
    if a.judge:  # measure one again and keep the others
        old = judges.CALIBRATION
        kept = json.loads(old.read_text(encoding="utf-8")) if old.exists() else {}
        report = {**kept, a.judge: report[a.judge]}
    judges.CALIBRATION.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for name, r in report.items():
        ok, why = judges.trust(name)
        print(f"{name}: precision {r['precision']}, recall {r['recall']}, {r['labels']} labels. "
              + ("Can block a release." if ok else f"Advice only: {why}."))  # fmt: skip
        for w in r["wrong"]:
            print(f"  wrong on {w['id']}, expected {w['expected']}: {w['reason'][:160]}")
    print(f"Measured {'/'.join(judges.judge_model())} in {time.time() - started:.0f} s")
    return 0


def _add(a: argparse.Namespace) -> int:
    from evals.harness import REGRESSIONS, load_cases

    known = {c.id for c in load_cases()}
    rows = [Case.model_validate(r) for r in json.loads(a.file.read_text(encoding="utf-8"))]
    new = [c for c in rows if c.id not in known]
    if new:
        text = yaml.safe_dump(
            [c.model_dump(exclude_unset=True) for c in new], sort_keys=False, allow_unicode=True
        )
        with REGRESSIONS.open("a", encoding="utf-8", newline="\n") as f:
            f.write("\n" + text)
    print(f"Added {len(new)} tests, {len(rows) - len(new)} were already there. Read them for "
          "personal details before you commit.")  # fmt: skip
    return 0


def _local(a: argparse.Namespace) -> int:
    from evals.online import Evaluator, ReviewError
    from evals.store import EvalStore

    if not a.db.exists():
        print(f"There is no {a.db}.", file=sys.stderr)
        return 2
    evaluator = Evaluator(EvalStore(a.db))
    if a.command == "decide":
        try:
            evaluator.decide(a.trace_id, a.ruling == "real", a.by, a.note)
        except ReviewError as e:
            print(e, file=sys.stderr)
            return 1
        print("Saved.")
        return 0
    evaluator.drain()
    queue = evaluator.summary()["queue"]
    for row in queue:
        print(f"{datetime.fromtimestamp(row['at']):%Y-%m-%d %H:%M} {row['trace_id']}")
        print("\n".join(f"  {r}" for r in row["reasons"]))
    print(f"{len(queue)} to review.")
    return 0


def main(argv: list[str] | None = None) -> int:
    cli = argparse.ArgumentParser(prog="python -m evals", description=__doc__,
                                  formatter_class=argparse.RawDescriptionHelpFormatter)  # fmt: skip
    commands = cli.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run")
    run.add_argument("--judges", choices=("off", "on"), default="off")
    run.add_argument("--live-model", action="store_true", help="real model for the call cases")
    run.add_argument("--only", default="", help="case IDs, separated by commas")
    run.add_argument("--report", type=Path, help="write the full result as JSON")
    run.add_argument("--summary", type=Path, help="append a Markdown summary to this file")
    run.add_argument("--otlp", type=Path, help="write the traces in OpenTelemetry's JSON format")
    calibrate = commands.add_parser("calibrate")
    calibrate.add_argument("--workers", type=int, default=4)
    calibrate.add_argument("--judge", choices=("", *judges.JUDGES), default="")
    commands.add_parser("add").add_argument("file", type=Path)
    review = commands.add_parser("review")
    decide = commands.add_parser("decide")
    decide.add_argument("trace_id")
    decide.add_argument("ruling", choices=("real", "fine"))
    decide.add_argument("--by", required=True)
    decide.add_argument("--note", default="")
    for c in (review, decide):
        c.add_argument("--db", type=Path, default=DB)
    a = cli.parse_args(argv)
    logging.basicConfig(level=logging.ERROR)
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    do = {"run": _run, "calibrate": _calibrate, "add": _add, "review": _local, "decide": _local}
    return do[a.command](a)


if __name__ == "__main__":
    sys.exit(main())
