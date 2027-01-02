"""The code behind each check in ``agents/skills``. Every function stands alone.

A function receives only the inputs its SKILL.md declares, and returns a ``SkillResult``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from agents.contracts import SkillResult
from src.catalog.store import get_catalog
from src.safety import california, faa, guard, insurance
from src.safety.registry import Registry, get_registry
from src.safety.schemas import MemberProfile
from src.sales.grounding import price_errors
from src.sales.understanding import _EMERGENCY

HAS_MEDICINE = ("printed", "inferred", "uncertain", "unknown")


def _registry() -> Registry:
    return get_registry(get_catalog())


def _medicines(cart: dict[str, int], registry: Registry) -> list[str]:
    return [n for n in cart if registry.contents(n).basis in HAS_MEDICINE]


def _from_check(check: guard.CheckResult, failed: str, cart: dict[str, int]) -> SkillResult:
    items = [n for n in cart if any(f"item {n}," in f for f in check.findings)]
    verdict = failed if check.findings else "ADVICE" if check.advice else "PASS"
    data = check.model_dump(include={"ingredients", "conflict_keys", "unverified_items", "grams"})
    return SkillResult(
        verdict=verdict, findings=check.findings, advice=check.advice, items=items, data=data
    )


def intake(
    problem: str,
    severity: str,
    age_group: str,
    pregnant: bool,
    is_pilot: bool,
    self_check: list[bool],
    conditions: list[str],
) -> SkillResult:
    if _EMERGENCY.search(problem):
        return SkillResult(
            verdict="BLOCK",
            findings=[
                "This may be an emergency. Call 911 now. For thoughts of suicide, call or text "
                "988. For poisoning, call 1-800-222-1222."
            ],
            data={"emergency": True},
        )
    findings, advice = [], []
    if severity == "severe":
        findings.append("Severe problems need a clinician before you choose a medicine.")
    if pregnant:
        findings.append("Our sources have no pregnancy rules, so a clinician must review medicine.")
    if age_group == "under_18":
        findings.append(
            "Our sources have no rules for children, so a clinician must review medicine."
        )
    if is_pilot and any(self_check):
        advice.append(
            "You answered yes to an FAA self-check question. Do not fly today (14 CFR 61.53)."
        )
    stay_down = bool(advice)
    if conditions:
        advice.append(
            f"You mentioned {' and '.join(conditions)}. Our checks cover that for pain relievers "
            "only. Ask a pharmacist about every other medicine in this order."
        )
    return SkillResult(
        verdict="NEEDS_CLINICIAN" if findings else "ADVICE" if advice else "PASS",
        findings=findings,
        advice=advice,
        data={"emergency": False, "do_not_fly_today": stay_down},
    )


def ingredients(cart: dict[str, int]) -> SkillResult:
    registry, rows, unsure = _registry(), {}, []
    for number in _medicines(cart, registry):
        c = registry.contents(number)
        rows[number] = {
            "basis": c.basis,
            "text": c.text,
            "ingredients": [{"name": i.name, "unii": i.unii} for i in c.ingredients],
        }
        if c.basis != "printed":
            unsure.append(number)
    advice = (
        [
            f"The booklet doesn't print the ingredients of item {', '.join(unsure)}. Check the "
            "Drug Facts label."
        ]
        if unsure
        else []
    )
    return SkillResult(
        verdict="ADVICE" if advice else "PASS", advice=advice, items=unsure, data={"items": rows}
    )


def allergy(cart: dict[str, int], allergies: list[str], allergy_classes: list[str]) -> SkillResult:
    profile = MemberProfile(allergies=allergies, allergy_classes=allergy_classes)
    return _from_check(guard.allergy(cart, profile, _registry()), "BLOCK", cart)


def duplicates(
    cart: dict[str, int], medications: list[str], unrecognized_medications: list[str]
) -> SkillResult:
    registry = _registry()
    check = guard.duplicates(cart, medications, registry)
    if unrecognized_medications and _medicines(cart, registry):
        check.advice.append(
            f"We couldn't check this order against {' or '.join(unrecognized_medications)}. Our "
            "sources don't cover it. Ask a pharmacist before you use them together."
        )
    return _from_check(check, "NEEDS_CLINICIAN", cart)


def nsaids(
    cart: dict[str, int],
    medications: list[str],
    unrecognized_medications: list[str],
    conditions: list[str],
) -> SkillResult:
    profile = MemberProfile(
        medications=medications,
        unrecognized_medications=unrecognized_medications,
        conditions=conditions,
    )
    registry = _registry()
    check = guard.nsaids(cart, profile, registry)
    result = _from_check(check, "NEEDS_CLINICIAN", cart)
    flagged = set(check.ingredients)
    result.items = [n for n in cart if flagged & set(registry.contents(n).names)]
    return result


def acetaminophen(cart: dict[str, int], conditions: list[str]) -> SkillResult:
    registry = _registry()
    check = guard.acetaminophen(cart, registry, conditions)
    failed = "BLOCK" if check.grams > guard.MAX_ACETAMINOPHEN_GRAMS else "NEEDS_CLINICIAN"
    result = _from_check(check, failed, cart)
    result.items = [n for n in cart if "acetaminophen" in registry.contents(n).names]
    return result


def fly(
    cart: dict[str, int],
    is_pilot: bool,
    medications: list[str],
    unrecognized_medications: list[str],
    used_before: list[str],
) -> SkillResult:
    if not is_pilot:
        return SkillResult(verdict="NOT_APPLICABLE")
    registry = _registry()
    results = {n: faa.check_contents(registry.contents(n), used_before) for n in cart}
    current = {
        f"{m} (already taking)": faa.check_ingredient(registry.ingredients[m], used_before)
        for m in medications
    }
    findings, advice, items = [], [], []
    for key, r in {**results, **current}.items():
        label = f"Item {key}" if key in results else key
        if r.faa_status == "NO_GO":
            findings.append(f"DO NOT FLY. {label}: {r.rationale}")
        elif r.clearance_required:
            findings.append(f"{label}: {r.rationale}")
        elif r.faa_status != "N/A":
            advice.append(f"{label}: {r.rationale}")
        if key in results and (r.faa_status == "NO_GO" or r.clearance_required):
            items.append(key)
    if unrecognized_medications:
        note = (
            f"The FAA guide we use doesn't cover {', '.join(unrecognized_medications)}, which you "
            "already take. Don't fly until your AME agrees."
        )
        # Buying only bandages doesn't need an AME, but the reminder still matters.
        (findings if _medicines(cart, registry) else advice).append(note)
    return SkillResult(
        verdict="NEEDS_CLINICIAN" if findings else "ADVICE" if advice else "PASS",
        findings=findings,
        advice=advice,
        items=items,
        data={
            "items": {k: r.model_dump() for k, r in {**results, **current}.items()},
            "source": faa.SOURCE,
        },
    )


def healthspring(cart: dict[str, int], plan: str, allowance_cents: int | None) -> SkillResult:
    if plan != "HealthSpring_2026_Flex" or not cart:
        return SkillResult(verdict="NOT_APPLICABLE")
    r = insurance.verify(cart, plan, get_catalog(), allowance_cents)
    findings = [
        f"Item {n} is dual purpose. The booklet requires a doctor's recommendation for it."
        for n in r.dual_purpose_items
    ]
    return SkillResult(
        verdict="NEEDS_CLINICIAN" if findings else "ADVICE",
        findings=findings,
        advice=r.notes,
        items=r.dual_purpose_items,
        data=r.model_dump(),
    )


def aetna(cart: dict[str, int], plan: str) -> SkillResult:
    if plan != "Aetna_Better_Health_OTC" or not cart:
        return SkillResult(verdict="NOT_APPLICABLE")
    r = insurance.verify(cart, plan, get_catalog())
    blocked = r.qll_violations + [f"Item {n} is not on Aetna's list." for n in r.not_covered_items]
    needs = [f"Item {n} needs a prescription under Aetna Better Health." for n in cart]
    return SkillResult(
        verdict="BLOCK" if blocked else "NEEDS_CLINICIAN",
        findings=blocked or needs,
        advice=r.notes,
        items=r.not_covered_items or list(cart),
        data=r.model_dump(),
    )


def california_rules(cart: dict[str, int], age_group: str, in_california: bool) -> SkillResult:
    if not in_california:
        return SkillResult(verdict="NOT_APPLICABLE")
    registry = _registry()
    result = _from_check(california.check(cart, age_group == "under_18", registry), "BLOCK", cart)
    result.data = {
        "warnings": {
            n: text for n in cart if (text := california.warning_text(registry.contents(n)))
        }
    }
    return result


def grounding(cart: dict[str, int], shown_text: str) -> SkillResult:
    catalog = get_catalog()
    errors = [f"Item {n} is not in the catalog." for n in cart if catalog.get(n) is None]
    errors += price_errors(shown_text, catalog)
    return SkillResult(verdict="BLOCK" if errors else "PASS", findings=errors)


# Only these functions can run as skills, whatever a SKILL.md says.
ENTRYPOINTS: dict[str, Callable[..., SkillResult | Any]] = {
    f.__name__: f
    for f in (
        intake,
        ingredients,
        allergy,
        duplicates,
        nsaids,
        acetaminophen,
        fly,
        healthspring,
        aetna,
        california_rules,
        grounding,
    )
}
