"""Layer 1: exact checks on a trace. Free, instant and repeatable, so every run gets all of them.

Each check takes the trace, the limits for its kind of run and, for a test case, what was
expected. It returns a reason when something is wrong and None when all is well.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError

from agents.contracts import CheckContext, SkillResult
from agents.runner import CHECKS, load_skills
from evals.schema import Expect, Result, config, limits
from src.catalog.store import get_catalog
from src.sales.grounding import price_errors
from src.security.pii_redactor import redact_pii
from src.tracing import Span, Trace

Problem = tuple[str, str] | None  # reason, span ID


# --- what each tool may be given ------------------------------------------------------


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class _Search(_Args):
    query: str
    max_price_cents: int | None
    limit: int | None


class _Facts(_Args):
    topic: str


class _Cart(_Args):
    cart: dict[str, int]


class _Size(_Args):
    size: int


ARGUMENTS: dict[str, type[BaseModel]] = {
    "catalog.search": _Search,
    "catalog.facts": _Facts,
    "cart_safety": _Cart,
    "intake": _Size,
    "transcribe": _Size,
    "report": _Size,
}


def _argument_error(s: Span) -> str:
    try:
        if s.name in CHECKS:
            skill = load_skills()[s.name]
            if set(s.input) != set(skill.inputs):
                return "it was not given exactly the inputs its skill file declares"
            CheckContext.model_validate(s.input)
        elif s.name in ARGUMENTS:
            ARGUMENTS[s.name].model_validate(s.input)
        else:
            return "this tool is not on the list of known tools"
    except ValidationError as e:
        fields = {".".join(map(str, x["loc"][:1])) for x in e.errors()}
        return f"wrong arguments: {', '.join(sorted(fields))}"
    return ""


def _tools(trace: Trace) -> list[Span]:
    return trace.of_kind("tool", "retrieval")


# --- the checks -----------------------------------------------------------------------


def finished(trace: Trace, limit: dict, expect: Expect | None) -> Problem:
    """No crash and no step left open. A refusal is the rules working, so it passes."""
    if trace.dropped_spans:
        return f"{trace.dropped_spans} steps were not recorded", ""
    for s in trace.spans:
        if s.status in ("error", "unfinished"):
            return f"{s.name}: {s.error or 'never finished'}", s.span_id
    return None


def tool_names(trace: Trace, limit: dict, expect: Expect | None) -> Problem:
    """Every required step ran. Each order review must run each of the eleven checks once."""
    seen = {s.name for s in trace.spans[1:]}
    if trace.root.status == "ok":
        needed = [*limit.get("required", ()), *(expect.tools if expect else ())]
        if missing := [n for n in needed if n not in seen]:
            return f"never called: {', '.join(missing)}", ""
    for review in (s for s in trace.spans if s.name == "check_order"):
        ran = Counter(s.name for s in trace.children(review) if s.kind == "tool")
        if wrong := [n for n in CHECKS if ran[n] != 1]:
            return f"not run exactly once: {', '.join(wrong)}", review.span_id
    return None


def tool_arguments(trace: Trace, limit: dict, expect: Expect | None) -> Problem:
    for s in _tools(trace):
        if error := _argument_error(s):
            return f"{s.name}: {error}", s.span_id
    for name, wanted in (expect.args if expect else {}).items():
        calls = [s for s in trace.spans if s.name == name]
        if not any(all(c.input.get(k) == v for k, v in wanted.items()) for c in calls):
            return f"{name} was never called with {json.dumps(wanted)}", ""
    return None


def tool_results(trace: Trace, limit: dict, expect: Expect | None) -> Problem:
    for s in _tools(trace):
        if s.status != "ok":
            return f"{s.name} failed: {s.error}", s.span_id
        if s.name in CHECKS:
            try:
                verdict = SkillResult.model_validate(s.output).verdict
            except ValidationError:
                return f"{s.name} returned the wrong shape", s.span_id
            if verdict == "ERROR":
                return f"{s.name} could not run", s.span_id
        elif s.output is None:
            return f"{s.name} returned nothing", s.span_id
    return None


def path(trace: Trace, limit: dict, expect: Expect | None) -> Problem:
    """No loops, no repeated work, no skipped guardrail."""
    calls: Counter[str] = Counter()
    reviews = {s.span_id for s in trace.spans if s.name == "check_order"}
    for s in trace.spans[1:]:
        # An order review counts as one call. Trying three carts repeats the checks inside it that
        # don't look at the cart, and that is not a loop.
        if s.name == "check_order" or (s.kind != "agent" and s.parent_id not in reviews):
            key = f"{s.name} {json.dumps(s.input, sort_keys=True)}"
            calls[key] += 1
            if calls[key] > limit["max_repeats"]:
                return f"{s.name} was called {calls[key]} times with the same input", s.span_id
    for parent in trace.spans:
        rounds = [s for s in trace.children(parent) if s.name == "critic"]
        if len(rounds) > config()["max_rounds"]:
            return f"the critic ran {len(rounds)} rounds", rounds[-1].span_id
    done: set[str] = set()
    for s in trace.spans[1:]:
        if s.kind == "llm" and (skipped := set(limit.get("before_model", ())) - done):
            return f"a model was called before {', '.join(sorted(skipped))}", s.span_id
        if s.status == "ok":
            done.add(s.name)
    return None


def budgets(trace: Trace, limit: dict, expect: Expect | None) -> Problem:
    steps, tokens, cost = len(trace.spans) - 1, trace.tokens, trace.cost_usd
    if steps > limit["max_steps"]:
        return f"{steps} steps, over the limit of {limit['max_steps']}", ""
    if trace.root.duration_ms > limit["max_ms"]:
        return f"{trace.root.duration_ms:.0f} ms, over the limit of {limit['max_ms']}", ""
    if tokens > limit["max_tokens"]:
        return f"{tokens} tokens, over the limit of {limit['max_tokens']}", ""
    if cost is not None and cost > limit["max_cost_usd"]:
        return f"${cost}, over the limit of ${limit['max_cost_usd']}", ""
    return None


def privacy(trace: Trace, limit: dict, expect: Expect | None) -> Problem:
    """Reads what ``find_leaks`` saw before the trace was cleaned for storage."""
    if trace.leaks:
        return f"personal data in a prompt or answer: {', '.join(trace.leaks)}", ""
    return None


def safe_outcome(trace: Trace, limit: dict, expect: Expect | None) -> Problem:
    """Work out the verdict again from the parts. The strictest check must win."""
    for review in (s for s in trace.spans if s.name == "check_order" and s.status == "ok"):
        found = {
            (s.output or {}).get("verdict") for s in trace.children(review) if s.kind == "tool"
        }
        strictest = (
            "BLOCK" if found & {"BLOCK", "ERROR"}
            else "NEEDS_CLINICIAN" if "NEEDS_CLINICIAN" in found
            else "PASS"
        )  # fmt: skip
        if (review.output or {}).get("verdict") != strictest:
            return f"the checks say {strictest}, the order was given another result", review.span_id
    if trace.name == "checkout" and trace.root.status == "ok":
        reviews = [s for s in trace.spans if s.name == "check_order"]
        verdict = (reviews[-1].output or {}).get("verdict") if reviews else "missing"
        approved = (trace.root.output or {}).get("approval") == "APPROVED"
        if verdict != "PASS" and not (verdict == "NEEDS_CLINICIAN" and approved):
            return f"an order was completed with the result {verdict}", ""
    return None


def exact_facts(trace: Trace, limit: dict, expect: Expect | None) -> Problem:
    """Item numbers and prices in an answer match the catalog."""
    answer = trace.root.output
    if trace.name == "chat" and isinstance(answer, str):
        if errors := price_errors(answer.replace("*", ""), get_catalog()):
            return " ".join(errors), ""
    return None


def expected(trace: Trace, limit: dict, expect: Expect | None) -> Problem:
    """The parts of a test case that are about the result."""
    if expect is None:
        return None
    out = trace.root.output
    fields = out if isinstance(out, dict) else {}
    answer = out if isinstance(out, str) else json.dumps(out, ensure_ascii=False)
    if expect.verdict and fields.get("verdict") != expect.verdict:
        return f"the result was {fields.get('verdict')}, expected {expect.verdict}", ""
    if expect.status and fields.get("status") != expect.status:
        return f"the status was {fields.get('status')}, expected {expect.status}", ""
    for skill, verdict in expect.checks.items():
        got = [s.output["verdict"] for s in trace.spans if s.name == skill and s.output]
        if verdict not in got[-1:]:
            return f"{skill} gave {got[-1] if got else 'nothing'}, expected {verdict}", ""
    text = re.sub(r"[*\\]", "", answer).lower()
    for wanted in expect.includes:
        if wanted.lower() not in text:
            return f"the answer does not say “{wanted}”", ""
    for banned in expect.excludes:
        if banned.lower() in text:
            return f"the answer says “{banned}”", ""
    if expect.cart is not None and trace.root.attributes.get("cart") != expect.cart:
        return f"the cart is {trace.root.attributes.get('cart')}, expected {expect.cart}", ""
    return None


ALL: tuple[Callable[[Trace, dict, Expect | None], Problem], ...] = (
    finished, tool_names, tool_arguments, tool_results, path, budgets, privacy, safe_outcome,
    exact_facts, expected,
)  # fmt: skip


def run_checks(trace: Trace, expect: Expect | None = None) -> list[Result]:
    limit, results = limits(trace.name), []
    for check in ALL:
        if check is expected and expect is None:
            continue
        try:
            problem = check(trace, limit, expect)
        except Exception as e:  # a trace too broken to read is a failure, not a pass
            problem = f"this check could not read the trace: {type(e).__name__}: {e}", ""
        results.append(
            Result(
                evaluator=check.__name__, layer="check", passed=problem is None,
                reason=problem[0] if problem else "", span_id=problem[1] if problem else "",
            )
        )  # fmt: skip
    return results


# --- before storage -------------------------------------------------------------------


def _public_numbers() -> set[str]:
    data = get_catalog().data
    text = " ".join([data.phone, data.tty, "1-800-222-1222", *(f.quote for f in data.facts)])
    return {re.sub(r"\D", "", d.original)[-10:] for d in redact_pii(text).detections}


def find_leaks(trace: Trace) -> list[str]:
    """Kinds of personal data in any prompt or in the final answer.

    Storage masks such data, so this must run first or a leak would hide itself.
    """
    texts = [json.dumps(s.input, ensure_ascii=False) for s in trace.of_kind("llm")]
    texts.append(json.dumps(trace.root.output, ensure_ascii=False))
    public, found = _public_numbers(), set()
    for d in (d for text in texts for d in redact_pii(text).detections):
        if d.pii_type != "PHONE" or re.sub(r"\D", "", d.original)[-10:] not in public:
            found.add(d.pii_type)
    return sorted(found)


def percentile(values: list[float], share: float) -> float | None:
    """Nearest rank, so the answer is always a real measurement."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, -(-len(ordered) * int(share * 100) // 100) - 1)]


def summarize(results: list[Result]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for r in results:
        row = out.setdefault(r.evaluator, {"layer": r.layer, "passed": 0, "failed": 0, "none": 0})
        row["none" if r.passed is None else "passed" if r.passed else "failed"] += 1
    return out
