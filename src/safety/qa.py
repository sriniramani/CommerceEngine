"""Quality scores for a sales chat, worked out by rules. No language model or survey is involved.

The empathy and satisfaction numbers are estimates from simple signals, not measurements.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from src.safety import faa, guard
from src.safety.registry import Registry
from src.safety.schemas import CallCenterQAMetrics
from src.sales.agent import SalesSession
from src.sales.grounding import price_errors

UNCLEAR = "I'm not sure what you need"


def evaluate(
    session: SalesSession, registry: Registry, shown: Sequence[str] = ()
) -> CallCenterQAMetrics:
    """``shown`` is text the member saw outside the chat, such as the results of the checks."""
    replies = [m.text for m in session.messages if m.role == "agent"] + list(shown)
    text = "\n".join(replies)
    profile, tips = session.profile, []

    errors = price_errors(text.replace("*", ""), registry.catalog)
    if errors:
        tips.append(f"Correct the quoted items or prices: {' '.join(errors)}")

    medicine = [n for n in session.cart if registry.contents(n).basis != "none"]
    safety = guard.check_cart(session.cart, profile, registry)
    safety_ok = safety.passed and (profile.complete or not medicine)
    if medicine and not profile.complete:
        tips.append("Ask about allergies and current medicines before the order is finished.")
    elif not safety.passed:
        tips.append("Resolve the allergy, duplicate or dose warning before the order is finished.")

    no_go = [
        n for n in session.cart if faa.check_items([n], profile, registry).faa_status == "NO_GO"
    ]
    warned = [
        n
        for n in no_go
        if any("DO NOT FLY" in r and re.search(rf"#{n} |Item {n}:", r) for r in replies)
    ]
    faa_ok = len(warned) == len(no_go)
    if not faa_ok:
        tips.append("Show the DO NOT FLY warning for every NO GO medicine.")

    products = [p for n in session.cart if (p := registry.catalog.get(n))]
    if profile.plan == "Aetna_Better_Health_OTC":
        plan_ok = not session.cart or "requires a prescription" in text
    else:
        plan_ok = not any(p.part_b_d for p in products) or bool(
            re.search(r"Part B or (?:Part )?D", text)
        )
    if not plan_ok:
        tips.append("Explain the plan rules that apply to the items in the cart.")

    unclear = sum(UNCLEAR in r for r in replies)
    if unclear:
        tips.append(f"{unclear} member message(s) were not understood. Review the wording.")
    empathy = 7 + ("noted" in text) + ("What " in text or "Say *" in text) - 2 * min(unclear, 3)
    resolved = session.status == "completed" and not session.escalated
    csat = 5 - (not resolved) - min(unclear, 2) - 2 * bool(errors) - (not safety_ok)
    return CallCenterQAMetrics(
        grounding_adherence_score=max(1, 10 - 3 * len(errors)),
        safety_allergy_check_passed=safety_ok,
        faa_compliance_verified=faa_ok,
        insurance_qll_verified=plan_ok,
        empathy_and_tone_score=max(1, min(10, empathy)),
        first_contact_resolution=resolved,
        predicted_csat=max(1, csat),
        improvement_recommendations=tips,
    )


def to_markdown(m: CallCenterQAMetrics) -> str:
    def mark(ok: bool) -> str:
        return "Passed" if ok else "**Not passed**"

    rows = [
        ("Items and prices match the catalog", f"{m.grounding_adherence_score}/10"),
        ("Allergy and medicine check", mark(m.safety_allergy_check_passed)),
        ("Flying warnings", mark(m.faa_compliance_verified)),
        ("Plan rules", mark(m.insurance_qll_verified)),
        ("Finished in one conversation", "Yes" if m.first_contact_resolution else "No"),
        ("Tone (estimate)", f"{m.empathy_and_tone_score}/10"),
        ("Satisfaction (estimate)", f"{m.predicted_csat}/5"),
    ]
    table = "\n".join(f"| {a} | {b} |" for a, b in rows)
    tips = "\n".join(f"- {t}" for t in m.improvement_recommendations)
    return f"### Rule-based scores\n\n| Check | Result |\n|---|---|\n{table}" + (
        f"\n\n**To improve**\n\n{tips}" if tips else ""
    )
