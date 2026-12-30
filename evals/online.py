"""Evaluation of live traffic. It runs after the answer was sent, so it never slows a member.

- Every trace gets the exact checks.
- A share of the traces, and every failed or badly rated one, also gets the judges.
- Whatever fails goes to a person. A real failure becomes a test case.

``EVAL_JUDGE=1`` turns the judges on. They are off by default because they send trace text to a
model. Traces with health details are skipped unless ``EVAL_JUDGE_PRIVATE=1``: set that only for
a model you run yourself or a provider you have a health-data agreement with.
"""

from __future__ import annotations

import json
import logging
import math
import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from evals import checks
from evals.judges import JUDGES, Ask, model_ask, run_judges, trust
from evals.schema import Case, Expect, config, limits
from evals.store import EvalStore
from src.tracing import Trace

logger = logging.getLogger(__name__)


def _flag(name: str) -> bool:
    return os.environ.get(name, "") == "1"


@dataclass(frozen=True)
class EvalSettings:
    judge: bool = field(default_factory=lambda: _flag("EVAL_JUDGE"))
    judge_private: bool = field(default_factory=lambda: _flag("EVAL_JUDGE_PRIVATE"))
    sample: float = field(default_factory=lambda: float(os.environ.get("EVAL_SAMPLE", "0.10")))
    keep_days: int = field(default_factory=lambda: int(os.environ.get("EVAL_TRACE_DAYS", "30")))

    def __post_init__(self) -> None:
        if not 0 <= self.sample <= 1 or self.keep_days < 1:
            raise ValueError("EVAL_SAMPLE must be 0 to 1, and EVAL_TRACE_DAYS at least 1")


class ReviewError(Exception):
    """A review that can't be saved. The message is shown to staff."""


class Evaluator:
    def __init__(
        self,
        store: EvalStore,
        settings: EvalSettings | None = None,
        clean: Callable[[Trace], Trace] = lambda t: t,
        ask: Ask | None = None,
        on_alert: Callable[[dict[str, Any]], None] = lambda a: None,
    ) -> None:
        self.store = store
        self.settings = settings or EvalSettings()
        self.clean, self.on_alert, self._ask = clean, on_alert, ask
        self._alerted: set[str] = set()
        self._draining = threading.Lock()
        self._wake, self._stop = threading.Event(), threading.Event()
        self._thread: threading.Thread | None = None
        self._purged = 0.0

    # --- taking traces in ---------------------------------------------------------------

    def record(self, trace: Trace) -> None:
        """The sink for ``tracing.run``. Look for leaks first: cleaning would hide them."""
        trace.leaks = checks.find_leaks(trace)
        self.store.add(self.clean(trace))
        self._wake.set()

    def bad_feedback(self, session_id: str) -> None:
        """A member gave a low rating: judge and review the last few runs of that session."""
        self.store.run(
            "UPDATE traces SET state = 'WAITING', force_judges = 1 WHERE trace_id IN ("
            "SELECT trace_id FROM traces WHERE session_id = ? AND body IS NOT NULL "
            "AND run IN ('chat', 'review_order', 'checkout') ORDER BY at DESC LIMIT 5)",
            session_id,
        )
        self._wake.set()

    def start(self) -> None:
        if self._thread is None:
            self._stop.clear()
            self._thread = threading.Thread(target=self._work, name="evaluator", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout=70)  # one judge call can take a minute
            self._thread = None

    def _work(self) -> None:
        while not self._stop.is_set():
            self._wake.wait(timeout=60)
            self._wake.clear()
            try:
                self.drain()
            except Exception:
                logger.exception("Evaluation stopped early. It will try again.")
                self._stop.wait(5)

    # --- grading ------------------------------------------------------------------------

    def drain(self) -> int:
        """Grade everything that is waiting. Returns how many traces that was."""
        done = 0
        with self._draining:
            while not self._stop.is_set():
                waiting = self.store.rows(
                    "SELECT trace_id, force_judges FROM traces WHERE state = 'WAITING' "
                    "ORDER BY at LIMIT 50"
                )
                if not waiting:
                    break
                for row in waiting:
                    if self._stop.is_set():
                        break
                    self._grade(row["trace_id"], bool(row["force_judges"]))
                    done += 1
            if time.time() - self._purged > 3600:
                self._purged = time.time()
                self.store.purge(self.settings.keep_days)
        if done:
            self._raise_alerts()
        return done

    def _grade(self, trace_id: str, forced: bool) -> None:
        try:
            trace = self.store.trace(trace_id)
        except Exception:  # one unreadable row must not hold up the queue
            logger.exception(f"Trace {trace_id} can't be read")
            trace = None
        if trace is None:
            self.store.run("UPDATE traces SET state = 'UNREADABLE' WHERE trace_id = ?", trace_id)
            return
        results = checks.run_checks(trace)
        failed = any(r.passed is False for r in results)
        sampled = int(trace_id[:8], 16) / 0x1_0000_0000 < self.settings.sample
        if self._may_judge(trace) and (forced or failed or sampled):
            results += run_judges(trace, self._judge())
        reasons = [f"{r.evaluator}: {r.reason}" for r in results if r.passed is False]
        if forced:
            reasons.append("A member gave this visit a low rating.")
        self.store.finish(trace, results, reasons)

    def _may_judge(self, trace: Trace) -> bool:
        return self.settings.judge and (not trace.private or self.settings.judge_private)

    def _judge(self) -> Ask:
        if self._ask is None:
            self._ask = model_ask()
        return self._ask

    # --- alerts -------------------------------------------------------------------------

    def alerts(self) -> list[dict[str, Any]]:
        """Pass rates that fell, and runs that got slow."""
        found, d = [], config()["drift"]
        for row in self.store.rows("SELECT DISTINCT evaluator FROM results"):
            name = row["evaluator"]
            got = [
                r["passed"]
                for r in self.store.rows(
                    "SELECT passed FROM results WHERE evaluator = ? AND passed IS NOT NULL "
                    "ORDER BY id DESC LIMIT ?", name, d["recent"] + d["baseline"],
                )
            ]  # fmt: skip
            new, old = got[: d["recent"]], got[d["recent"] :]
            if len(old) < d["min_baseline"]:
                continue
            now, before = sum(new) / len(new), sum(old) / len(old)
            both = sum(got) / len(got)
            noise = math.sqrt(both * (1 - both) * (1 / len(new) + 1 / len(old)))
            # Large enough to matter, and too large to be chance (about 1 in 40).
            if before - now > d["max_drop"] and before - now > 1.96 * noise:
                found.append(
                    {"kind": "drift", "name": name, "message":
                     f"{name} passed {now:.0%} of the last {len(new)} runs, down from {before:.0%}"}
                )  # fmt: skip
        for name, row in self._speeds().items():
            if row["runs"] >= 20 and row["p95_ms"] > limits(name)["max_ms"]:
                found.append(
                    {"kind": "slow", "name": name, "message":
                     f"{name} takes {row['p95_ms']:.0f} ms at P95, over {limits(name)['max_ms']}"}
                )  # fmt: skip
        return found

    def _raise_alerts(self) -> None:
        """Tell someone once, when an alert starts. It can start again after it ends."""
        current = {f"{a['kind']}:{a['name']}": a for a in self.alerts()}
        for key in current.keys() - self._alerted:
            logger.warning(f"Evaluation alert: {current[key]['message']}")
            self.on_alert(current[key])
        self._alerted = set(current)

    # --- for staff ----------------------------------------------------------------------

    def _speeds(self) -> dict[str, dict[str, Any]]:
        out = {}
        for row in self.store.rows("SELECT DISTINCT run FROM traces"):
            last = self.store.rows(
                "SELECT duration_ms, tokens, cost_usd, status FROM traces WHERE run = ? "
                "ORDER BY at DESC LIMIT 500", row["run"],
            )  # fmt: skip
            times = [r["duration_ms"] for r in last]
            costs = [r["cost_usd"] for r in last]
            out[row["run"]] = {
                "runs": len(last),
                "errors": sum(r["status"] == "error" for r in last),
                "p50_ms": checks.percentile(times, 0.50),
                "p95_ms": checks.percentile(times, 0.95),
                "tokens": sum(r["tokens"] for r in last),
                "cost_usd": None if None in costs else round(sum(costs), 4),
            }
        return out

    def summary(self, days: int = 7) -> dict[str, Any]:
        since = time.time() - days * 86_400
        rows = self.store.rows(
            "SELECT evaluator, layer, COALESCE(SUM(passed), 0) AS passed, COUNT(passed) AS graded, "
            "COUNT(*) - COUNT(passed) AS no_answer FROM results WHERE at > ? "
            "GROUP BY evaluator, layer ORDER BY layer, evaluator", since,
        )  # fmt: skip
        queue = self.store.rows("SELECT * FROM reviews WHERE status = 'OPEN' ORDER BY at LIMIT 50")
        count = self.store.rows(
            "SELECT COALESCE(SUM(status = 'OPEN'), 0) AS open, MIN(CASE WHEN status = 'OPEN' "
            "THEN at END) AS oldest, COUNT(test_case) AS cases FROM reviews"
        )[0]
        return {
            "days": days,
            "evaluators": [
                {**dict(r), "rate": r["passed"] / r["graded"] if r["graded"] else None}
                for r in rows
            ],
            "runs": self._speeds(),
            "alerts": self.alerts(),
            "waiting": self.store.rows(
                "SELECT COUNT(*) AS n FROM traces WHERE state = 'WAITING'"
            )[0]["n"],
            "open_reviews": count["open"],
            "oldest_review_days": int((time.time() - count["oldest"]) / 86_400)
            if count["oldest"] else None,
            "test_cases": count["cases"],
            "judges": {
                "on": self.settings.judge,
                "health_details": self.settings.judge_private,
                "sample": self.settings.sample,
                "trusted": [j for j in JUDGES if self.settings.judge and trust(j)[0]],
            },
            "queue": [
                {"trace_id": r["trace_id"], "at": r["at"], "reasons": json.loads(r["reasons"])}
                for r in queue
            ],
        }  # fmt: skip

    def detail(self, trace_id: str) -> dict[str, Any] | None:
        trace = self.store.trace(trace_id)
        if trace is None:
            return None
        found = self.store.rows("SELECT * FROM reviews WHERE trace_id = ?", trace_id)
        return {
            "trace": trace.model_dump(mode="json"),
            "results": [r.model_dump() for r in self.store.results(trace_id)],
            "review": dict(found[0]) if found else None,
            "request": request_text(trace),
            "can_be_a_test": trace.name in ("chat", "review_order"),
        }

    def decide(
        self,
        trace_id: str,
        real: bool,
        reviewer: str,
        note: str = "",
        expect: Expect | None = None,
        text: str = "",
        no_personal_details: bool = False,
    ) -> Case | None:
        """A person's ruling. A real failure with an ``expect`` becomes a test case."""
        found = self.store.rows("SELECT status FROM reviews WHERE trace_id = ?", trace_id)
        if not found or found[0]["status"] != "OPEN":
            raise ReviewError("This run is not waiting for a review.")
        case = None
        if real and expect:
            if not no_personal_details:
                raise ReviewError("Confirm that the test holds no personal details.")
            trace = self.store.trace(trace_id)
            if trace is None:
                raise ReviewError("The content of this run was already deleted.")
            case = to_case(trace, expect, note, text)
        self.store.run(
            "UPDATE reviews SET status = ?, reviewer = ?, note = ?, test_case = ? "
            "WHERE trace_id = ?",
            "REAL" if real else "NOT_A_PROBLEM", reviewer, note,
            case.model_dump_json(exclude_unset=True) if case else None, trace_id,
        )  # fmt: skip
        return case

    def test_cases(self) -> list[dict[str, Any]]:
        rows = self.store.rows("SELECT test_case FROM reviews WHERE test_case IS NOT NULL")
        return [json.loads(r["test_case"]) for r in rows]


def request_text(trace: Trace) -> str:
    given = trace.root.input if isinstance(trace.root.input, dict) else {}
    return given["messages"][-1] if given.get("messages") else ""


def to_case(trace: Trace, expect: Expect, why: str, text: str = "") -> Case:
    """Turn a stored run into a test that starts from the same state."""
    if trace.name == "chat":
        given = {**trace.root.input, "messages": [text.strip() or request_text(trace)]}
        kind = "chat"
    elif trace.name == "review_order":
        review = next((s for s in trace.spans if s.name == "check_order"), None)
        if review is None:
            raise ReviewError("This run stopped before the checks, so it can't be a test.")
        given, kind = {"context": review.input}, "order"
        if text.strip():
            given["context"] = {**given["context"], "problem": text.strip()}
    else:
        raise ReviewError("Only chats and order reviews can become tests.")
    return Case(
        id=f"live-{trace.trace_id[:12]}", run=kind, why=why or "Failed in live use",
        input=given, expect=expect,
    )  # fmt: skip
