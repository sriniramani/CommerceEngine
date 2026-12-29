"""Fitness-to-fly checks from the FAA guide to over-the-counter medicines (08/28/2024).

The guide is not all-inclusive. Medicine it does not list is never reported as GO: the pilot is told
not to fly on it until an aviation medical examiner (AME) agrees. The DO NOT FLY block is kept for
what the guide lists as NO GO, so that it keeps its force.
"""

from __future__ import annotations

from collections.abc import Iterable

from src.safety.registry import Contents, Ingredient, Registry
from src.safety.schemas import MemberProfile, PilotFitnessResult

SELF_CHECK = (
    "Am I sick?",
    "Am I having trouble clearing my ears at ground level?",
    "Do I feel bad enough that I keep thinking about how I feel?",
    "Are others asking me if I am ok?",
    "Do I feel good enough to fly ONLY if I take medication?",
    "Am I getting worse?",
)
GROUND_TRIAL_HOURS = 48
INTERVALS = 5
SOURCE = "FAA OTC guide, 08/28/2024"


def hours_text(hours: int) -> str:
    days = f" ({hours // 24} days)" if hours % 24 == 0 else ""
    return f"{hours} hours{days}"


def _no_go(i: Ingredient, interval: int | None) -> tuple[int, bool, str]:
    """(hours, whether clearance is also needed, reason) for one NO GO ingredient."""
    page = f"page {i.faa_page}"
    if i.faa_wait_hours:
        return (
            i.faa_wait_hours,
            False,
            f"{i.name}: wait {hours_text(i.faa_wait_hours)} after the last dose ({page})",
        )
    if "sedating" in i.classes:
        # The guide says waits for these are longer than the timetable but gives no figure.
        # Dimenhydrinate is a form of diphenhydramine, so it waits at least as long.
        hours = max(INTERVALS * (interval or 24), 60)
        return (
            hours,
            True,
            f"{i.name}: wait more than {hours_text(hours)} after the last dose, and ask your AME. "
            f"The FAA guide gives no exact time for this sedating antihistamine ({page})",
        )
    if interval:
        hours = INTERVALS * interval
        return (
            hours,
            False,
            f"{i.name}: wait {hours_text(hours)} after the last dose, which is 5 times the usual "
            f"{interval}-hour dosing interval ({page}). Check your label's interval",
        )
    return 0, True, f"{i.name}: no set waiting time. {i.note or 'Ask your AME.'} ({page})"


def check_contents(contents: Contents, used_before: Iterable[str] = ()) -> PilotFitnessResult:
    """Fitness result for one item, as if the member is a pilot."""
    if contents.basis == "none":
        return PilotFitnessResult(is_pilot=True, faa_status="N/A", rationale="Not a medicine.")
    grounded, unlisted, notes, hours, clearance = [], [], [], 0, False
    for i in contents.ingredients:
        interval = contents.interval_hours or i.interval_hours
        if i.faa == "no_go" and (not contents.topical or "eye_gel" in i.classes):
            wait, clear, reason = _no_go(i, interval)
            grounded.append(i.name)
            notes.append(reason)
            hours, clearance = max(hours, wait), clearance or clear
        elif i.faa == "no_go" or (i.faa is None and not contents.topical):
            unlisted.append(i.name)  # skin products are "almost all allowed" (page 7)
    if grounded:
        return PilotFitnessResult(
            is_pilot=True,
            faa_status="NO_GO",
            wait_time_hours=hours,
            rationale="; ".join(notes) + ".",
            disqualifying_ingredients=grounded,
            clearance_required=clearance,
        )
    if unlisted or (contents.basis == "unknown" and not contents.topical):
        what = f"for {', '.join(unlisted)} in this form" if unlisted else "for this product"
        return PilotFitnessResult(
            is_pilot=True,
            faa_status="CONDITIONAL_GROUND_TRIAL",
            wait_time_hours=GROUND_TRIAL_HOURS,
            rationale=f"The FAA guide gives no answer {what}. Don't fly on it until your AME "
            "agrees, and never within 48 hours of trying something new.",
            clearance_required=True,
        )
    cautions = " ".join(dict.fromkeys(i.note for i in contents.ingredients if i.note))
    known = set(used_before)
    if contents.ingredients and all(i.name in known for i in contents.ingredients):
        return PilotFitnessResult(
            is_pilot=True,
            faa_status="GO",
            rationale=f"Listed as generally safe to fly, and you've used it with no side effects. "
            f"{cautions}".strip(),
        )
    longest = contents.interval_hours or max(
        (i.interval_hours or 0 for i in contents.ingredients), default=0
    )
    trial = max(GROUND_TRIAL_HOURS, INTERVALS * longest)
    return PilotFitnessResult(
        is_pilot=True,
        faa_status="CONDITIONAL_GROUND_TRIAL",
        wait_time_hours=trial,
        rationale=f"Generally safe to fly. If this is your first time using it, stay on the "
        f"ground for {hours_text(trial)} and fly only if you have no side effects. "
        f"{cautions}".strip(),
    )


def check_ingredient(ingredient: Ingredient, used_before: Iterable[str] = ()) -> PilotFitnessResult:
    contents = Contents(basis="printed", ingredients=(ingredient,), strengths=(None,))
    return check_contents(contents, used_before)


_RANK = {"N/A": 0, "GO": 1, "CONDITIONAL_GROUND_TRIAL": 2, "NO_GO": 3}


def check_items(
    numbers: Iterable[str], profile: MemberProfile, registry: Registry
) -> PilotFitnessResult:
    """The strictest result across several items."""
    if not profile.is_pilot:
        return PilotFitnessResult(
            is_pilot=False, faa_status="N/A", rationale="The member did not mention flying."
        )
    numbers = list(numbers)
    results = [check_contents(registry.contents(n), profile.used_before) for n in numbers]
    status = max((r.faa_status for r in results), key=_RANK.__getitem__, default="N/A")
    if status == "N/A":
        return PilotFitnessResult(
            is_pilot=True, faa_status="N/A", rationale="No medicine to check."
        )
    worst = [(n, r) for n, r in zip(numbers, results, strict=True) if r.faa_status == status]
    return PilotFitnessResult(
        is_pilot=True,
        faa_status=status,
        wait_time_hours=max(r.wait_time_hours for _, r in worst),
        rationale=" ".join(f"Item {n}: {r.rationale}" for n, r in worst),
        disqualifying_ingredients=list(
            dict.fromkeys(i for _, r in worst for i in r.disqualifying_ingredients)
        ),
        clearance_required=any(r.clearance_required for _, r in worst),
    )


def do_not_fly_block(numbers: Iterable[str], profile: MemberProfile, registry: Registry) -> str:
    """The mandatory warning for NO GO items, or "" if there are none."""
    lines = []
    for n in numbers:
        r = check_contents(registry.contents(n), profile.used_before)
        if r.faa_status == "NO_GO":
            product = registry.catalog.get(n)
            lines.append(f"> - **#{n} {product.name if product else ''}** {r.rationale}")
    for name in profile.medications or []:
        r = check_ingredient(registry.ingredients[name], profile.used_before)
        if r.faa_status == "NO_GO":
            lines.append(f"> - **{name}** (you take this) {r.rationale}")
    if not lines:
        return ""
    return (
        "> **⛔ DO NOT FLY**\n>\n"
        + "\n".join(lines)
        + f"\n>\n> Source: {SOURCE}; 14 CFR 61.53. When in doubt, do not fly."
    )
