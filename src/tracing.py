"""Traces: one record per agent run, made of nested spans.

The same shape is used on a laptop, in CI and in production, so a failed production run can be
replayed as a test. ``to_otlp`` writes OpenTelemetry's JSON format for any collector.

    with run("chat", session_id=..., input=..., sink=save) as root:
        with span("catalog.search", "retrieval", {"query": "cough"}) as s:
            s.output = ...

Outside a run, ``span`` records nothing, so shared code can call it freely.
"""

from __future__ import annotations

import hashlib
import json
import logging
import secrets
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field
from pydantic_core import to_jsonable_python

logger = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[1]
MAX_SPANS = 1000
MAX_TEXT = 8000

Kind = Literal["agent", "llm", "tool", "retrieval", "guardrail"]
Status = Literal["ok", "refused", "error", "unfinished"]
# OpenTelemetry's names (GenAI conventions 1.37). It has none for the other two kinds.
OPERATIONS = {"agent": "invoke_agent", "llm": "chat", "tool": "execute_tool"}


class Span(BaseModel):
    span_id: str
    parent_id: str | None = None
    name: str
    kind: Kind
    started_at: float = 0.0  # seconds since 1970
    duration_ms: float = 0.0
    status: Status = "unfinished"
    error: str = ""
    input: Any = None
    output: Any = None
    attributes: dict[str, Any] = Field(default_factory=dict)


class Trace(BaseModel):
    trace_id: str
    session_id: str
    agent_version: str
    spans: list[Span]  # the first is the root
    dropped_spans: int = 0
    private: bool = False  # holds health details: never sent to a judge model without permission
    leaks: list[str] = Field(default_factory=list)  # kinds of personal data found, not the values

    @property
    def root(self) -> Span:
        return self.spans[0]

    @property
    def name(self) -> str:
        return self.root.name

    def of_kind(self, *kinds: Kind) -> list[Span]:
        return [s for s in self.spans[1:] if s.kind in kinds]

    def children(self, parent: Span) -> list[Span]:
        return [s for s in self.spans if s.parent_id == parent.span_id]

    @property
    def tokens(self) -> int:
        return sum(
            s.attributes.get("input_tokens", 0) + s.attributes.get("output_tokens", 0)
            for s in self.of_kind("llm")
        )

    @property
    def cost_usd(self) -> float | None:
        """None if any model call has no known price. A partial total would look too low."""
        costs = [s.attributes.get("cost_usd") for s in self.of_kind("llm")]
        return None if None in costs else round(sum(costs), 6)


@dataclass
class _Active:
    trace: Trace
    parent: Span


_active: ContextVar[_Active | None] = ContextVar("trace", default=None)


def plain(value: Any) -> Any:
    """A JSON copy, so later changes to the object don't rewrite history. Long text is cut."""

    def cut(v: Any) -> Any:
        if isinstance(v, str):
            return v if len(v) <= MAX_TEXT else f"{v[:MAX_TEXT]}… [cut, {len(v)} characters]"
        if isinstance(v, dict):
            return {str(k): cut(x) for k, x in v.items()}
        return [cut(x) for x in v] if isinstance(v, list) else v

    return cut(to_jsonable_python(value, fallback=str))


@contextmanager
def _timed(s: Span) -> Iterator[Span]:
    started = time.perf_counter()
    try:
        yield s
        s.status = "ok" if s.status == "unfinished" else s.status
    except BaseException as e:
        # A refusal is the rules working. Anything else is a fault.
        s.status = "refused" if getattr(e, "refusal", False) else "error"
        s.error = f"{type(e).__name__}: {e}"[:500]
        raise
    finally:
        s.duration_ms = round((time.perf_counter() - started) * 1000, 3)
        s.output, s.attributes = plain(s.output), plain(s.attributes)


def _new(name: str, kind: Kind, value: Any, attributes: dict[str, Any], parent: str | None) -> Span:
    return Span(
        span_id=secrets.token_hex(8), parent_id=parent, name=name, kind=kind,
        started_at=time.time(), input=plain(value), attributes=attributes,
    )  # fmt: skip


@contextmanager
def span(name: str, kind: Kind, input: Any = None, **attributes: Any) -> Iterator[Span]:
    active = _active.get()
    if active is None or len(active.trace.spans) >= MAX_SPANS:
        if active:
            active.trace.dropped_spans += 1
        yield Span(span_id="", name=name, kind=kind)
        return
    made = _new(name, kind, input, attributes, active.parent.span_id)
    active.trace.spans.append(made)
    token = _active.set(_Active(active.trace, made))
    try:
        with _timed(made):
            yield made
    finally:
        _active.reset(token)


@contextmanager
def run(
    name: str, *, session_id: str = "", input: Any = None, sink: Callable[[Trace], Any]
) -> Iterator[Span]:
    """Record a whole run and hand it to ``sink``. A run inside a run becomes one of its spans."""
    if _active.get():
        with span(name, "agent", input) as s:
            yield s
        return
    root = _new(name, "agent", input, {}, None)
    trace = Trace(
        trace_id=secrets.token_hex(16), session_id=session_id, agent_version=agent_version(),
        spans=[root],
    )  # fmt: skip
    token = _active.set(_Active(trace, root))
    try:
        with _timed(root):
            yield root
    finally:
        _active.reset(token)
        try:
            sink(trace)
        except Exception:  # losing a trace must never lose the member's answer
            logger.exception("A trace could not be saved")


def mark_private() -> None:
    """The current run holds health details."""
    if active := _active.get():
        active.trace.private = True


@lru_cache(maxsize=1)
def agent_version() -> str:
    """A fingerprint of the code, prompts, rules and skill files behind an answer."""
    total = hashlib.sha256()
    for folder in ("agents", "safeotc", "src"):
        for path in sorted((ROOT / folder).rglob("*")):
            if path.suffix in (".py", ".md", ".yaml", ".j2", ".json"):
                total.update(path.relative_to(ROOT).as_posix().encode())
                total.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return total.hexdigest()[:16]


# --- model calls ----------------------------------------------------------------------


@lru_cache(maxsize=1)
def _prices() -> dict[str, dict[str, float]]:
    path = Path(__file__).with_name("utils") / "model_prices.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def ask(name: str, model: Any, messages: list[Any], model_name: str) -> Any:
    """Call a LangChain model and record the prompt, the answer, the tokens and the cost."""
    from langchain_core.callbacks import get_usage_metadata_callback

    shown = [{"role": m.type, "content": m.content} for m in messages]
    with span(name, "llm", shown, model=model_name) as s, get_usage_metadata_callback() as usage:
        try:
            s.output = answer = model.invoke(messages)
        finally:
            used = usage.usage_metadata.values()
            if used:
                read = sum(u["input_tokens"] for u in used)
                written = sum(u["output_tokens"] for u in used)
                s.attributes |= {"input_tokens": read, "output_tokens": written}
                if price := _prices().get(model_name):
                    cost = (read * price["input"] + written * price["output"]) / 1_000_000
                    s.attributes["cost_usd"] = round(cost, 6)
        return answer


# --- OpenTelemetry --------------------------------------------------------------------


def _value(v: Any) -> dict[str, Any]:
    if isinstance(v, bool):
        return {"boolValue": v}
    if isinstance(v, int):
        return {"intValue": str(v)}
    if isinstance(v, float):
        return {"doubleValue": v}
    return {"stringValue": v if isinstance(v, str) else json.dumps(v)}


def to_otlp(trace: Trace) -> dict[str, Any]:
    """The body of a POST to an OpenTelemetry collector's ``/v1/traces``."""
    spans = []
    for s in trace.spans:
        values: dict[str, Any] = {
            "gen_ai.conversation.id": trace.session_id,
            "safeotc.span.kind": s.kind,
            "safeotc.input": s.input,
            "safeotc.output": s.output,
            "safeotc.status": s.status,
        }
        if s.kind in OPERATIONS:
            values["gen_ai.operation.name"] = OPERATIONS[s.kind]
        if s.kind == "agent":
            values |= {"gen_ai.agent.name": s.name, "safeotc.agent.version": trace.agent_version}
        if s.kind == "tool":
            values["gen_ai.tool.name"] = s.name
        if s.kind == "llm":
            values["gen_ai.request.model"] = s.attributes.get("model", "")
            for key in ("input_tokens", "output_tokens"):
                if key in s.attributes:
                    values[f"gen_ai.usage.{key}"] = s.attributes[key]
        values |= {
            f"safeotc.{k}": v
            for k, v in s.attributes.items()
            if k not in ("model", "input_tokens", "output_tokens")
        }
        if s.status == "error":
            values["error.type"] = s.error.split(":")[0]
        start = int(s.started_at * 1e9)
        spans.append(
            {
                "traceId": trace.trace_id,
                "spanId": s.span_id,
                "parentSpanId": s.parent_id or "",
                "name": f"{OPERATIONS.get(s.kind, s.kind)} {s.name}",
                "kind": 3 if s.kind == "llm" else 1,  # CLIENT or INTERNAL
                "startTimeUnixNano": str(start),
                "endTimeUnixNano": str(start + int(s.duration_ms * 1e6)),
                "attributes": [
                    {"key": k, "value": _value(v)} for k, v in values.items() if v is not None
                ],
                "status": {"code": 2, "message": s.error} if s.status == "error" else {"code": 1},
            }
        )
    service = [{"key": "service.name", "value": {"stringValue": "safeotc"}}]
    return {
        "resourceSpans": [
            {
                "resource": {"attributes": service},
                "scopeSpans": [{"scope": {"name": "src.tracing"}, "spans": spans}],
            }
        ]
    }
