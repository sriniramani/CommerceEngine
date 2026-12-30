"""Keeps traces, results and the review queue in one SQLite file, apart from the decision log.

``seal`` and ``open`` encrypt each trace, because it can hold health details. Results hold short
reasons and numbers, and stay after the trace itself is deleted, so trends survive.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from evals.schema import Result
from src.tracing import Trace

SCHEMA = """
CREATE TABLE IF NOT EXISTS traces (
  trace_id TEXT PRIMARY KEY, session_id TEXT NOT NULL, run TEXT NOT NULL, at REAL NOT NULL,
  status TEXT NOT NULL, duration_ms REAL NOT NULL, tokens INTEGER NOT NULL, cost_usd REAL,
  agent_version TEXT NOT NULL, state TEXT NOT NULL, force_judges INTEGER NOT NULL DEFAULT 0,
  body TEXT);
CREATE INDEX IF NOT EXISTS traces_state ON traces (state, at);
CREATE INDEX IF NOT EXISTS traces_session ON traces (session_id, at);
CREATE TABLE IF NOT EXISTS results (
  id INTEGER PRIMARY KEY, trace_id TEXT NOT NULL, run TEXT NOT NULL, evaluator TEXT NOT NULL,
  layer TEXT NOT NULL, passed INTEGER, reason TEXT NOT NULL, span_id TEXT NOT NULL,
  at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS results_trend ON results (evaluator, id);
CREATE INDEX IF NOT EXISTS results_trace ON results (trace_id);
CREATE TABLE IF NOT EXISTS reviews (
  trace_id TEXT PRIMARY KEY, reasons TEXT NOT NULL, status TEXT NOT NULL, at REAL NOT NULL,
  reviewer TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '', test_case TEXT);
"""


class EvalStore:
    def __init__(
        self,
        path: Path,
        seal: Callable[[Any, str], str] | None = None,
        open: Callable[[str, str], Any] | None = None,
    ) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._seal = seal or (lambda value, _: json.dumps(value))
        self._open = open or (lambda text, _: json.loads(text))
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        # A power cut may lose the last trace. That is a fair price for not slowing each request.
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.executescript(SCHEMA)

    def rows(self, sql: str, *args: Any) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def run(self, sql: str, *args: Any) -> int:
        with self._lock, self._db:
            return self._db.execute(sql, args).rowcount

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # --- traces -----------------------------------------------------------------------

    def add(self, trace: Trace) -> None:
        body = self._seal(trace.model_dump(mode="json"), f"trace:{trace.trace_id}")
        self.run(
            "INSERT INTO traces VALUES (?,?,?,?,?,?,?,?,?,'WAITING',0,?)",
            trace.trace_id, trace.session_id, trace.name, trace.root.started_at,
            trace.root.status, trace.root.duration_ms, trace.tokens, trace.cost_usd,
            trace.agent_version, body,
        )  # fmt: skip

    def trace(self, trace_id: str) -> Trace | None:
        found = self.rows("SELECT body FROM traces WHERE trace_id = ?", trace_id)
        if not found or found[0]["body"] is None:
            return None
        return Trace.model_validate(self._open(found[0]["body"], f"trace:{trace_id}"))

    def purge(self, days: int) -> int:
        """Delete the content of old traces. Results stay. Open reviews keep their trace."""
        return self.run(
            "UPDATE traces SET body = NULL WHERE body IS NOT NULL AND state = 'DONE' AND at < ? "
            "AND trace_id NOT IN (SELECT trace_id FROM reviews WHERE status = 'OPEN')",
            time.time() - days * 86_400,
        )

    # --- results ----------------------------------------------------------------------

    def finish(self, trace: Trace, results: list[Result], reasons: list[str]) -> None:
        """Save one round of results. Results for the same evaluator are replaced, not doubled."""
        with self._lock, self._db:
            for name in {r.evaluator for r in results}:
                self._db.execute(
                    "DELETE FROM results WHERE trace_id = ? AND evaluator = ?",
                    (trace.trace_id, name),
                )
            self._db.executemany(
                "INSERT INTO results VALUES (NULL,?,?,?,?,?,?,?,?)",
                [
                    (trace.trace_id, trace.name, r.evaluator, r.layer, r.passed, r.reason,
                     r.span_id, time.time())
                    for r in results
                ],
            )  # fmt: skip
            if reasons:
                # A trace someone already ruled on is not opened again.
                self._db.execute(
                    "INSERT INTO reviews (trace_id, reasons, status, at) VALUES (?,?,'OPEN',?) "
                    "ON CONFLICT (trace_id) DO UPDATE SET reasons = excluded.reasons "
                    "WHERE status = 'OPEN'",
                    (trace.trace_id, json.dumps(reasons), time.time()),
                )
            self._db.execute(
                "UPDATE traces SET state = 'DONE' WHERE trace_id = ?", (trace.trace_id,)
            )

    def results(self, trace_id: str) -> list[Result]:
        found = self.rows("SELECT * FROM results WHERE trace_id = ? ORDER BY id", trace_id)
        return [
            Result(
                evaluator=r["evaluator"], layer=r["layer"], reason=r["reason"],
                passed=None if r["passed"] is None else bool(r["passed"]), span_id=r["span_id"],
            )
            for r in found
        ]  # fmt: skip
