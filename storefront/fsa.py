"""Which items an FSA or HSA usually pays for, and a planner for money that is about to expire.

The rules follow IRS guidance. Each answer is one of three: usually eligible, needs a letter from a
clinician, or ask the plan. A plan makes the final decision, so "ask" is used whenever IRS wording
does not clearly cover an item.

The planner never fills a cart just to spend a balance. It takes the needs a person ticks, picks one
item for each, and says how much would still be lost.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Literal

from pydantic import BaseModel

from src.catalog.models import format_cents
from src.products import Listing, get_products

Status = Literal["eligible", "letter", "ask"]
YEAR = 2027
LIMIT_CENTS, CARRYOVER_CENTS = 350_000, 70_000  # Rev. Proc. 2026-35, section 3.16
RULE_URL = "https://www.irs.gov/pub/irs-drop/rp-26-35.pdf"
FAQ_URL = (
    "https://www.irs.gov/individuals/frequently-asked-questions-about-medical-expenses-"
    "related-to-nutrition-wellness-and-general-health"
)
PUB_URL = "https://www.irs.gov/publications/p502"

_MEDICINES = {
    "Allergy", "Anti-diarrheal, Laxatives & Digestive Health", "Anti-fungal",
    "Antacids & Acid Reducers", "Anticandidal (Yeast)", "Cold & Flu",
    "Hemorrhoidal Preparations", "Motion Sickness", "Pain Relievers & Fever Reducers",
    "Pediculicide (Lice Treatment)", "Smoking Cessation", "Wart Remover",
}  # fmt: skip
_SUPPLIES = {"Diagnostics", "First Aid", "Diabetes Care"}


class Fsa(BaseModel):
    status: Status
    label: str
    why: str
    url: str


ELIGIBLE_MEDICINE = Fsa(
    status="eligible", label="FSA/HSA eligible",
    why="Over-the-counter medicines can be paid from an FSA or HSA without a prescription.",
    url=FAQ_URL,
)  # fmt: skip
ELIGIBLE_SUPPLY = Fsa(
    status="eligible", label="FSA/HSA eligible",
    why="Bandages, medical supplies and home diagnostic devices count as medical care.",
    url=PUB_URL,
)  # fmt: skip
LETTER = Fsa(
    status="letter", label="Letter needed",
    why="Supplements count only if a medical practitioner recommends them to treat a condition "
    "a physician has diagnosed. Ask for a letter of medical necessity.",
    url=FAQ_URL,
)  # fmt: skip
ASK = Fsa(
    status="ask", label="Ask your plan",
    why="IRS guidance doesn't clearly cover this kind of item. Your plan decides.",
    url=PUB_URL,
)  # fmt: skip


def rule(p: Listing) -> Fsa:
    if p.supplement:
        return LETTER
    if p.category in _MEDICINES:
        # The booklet prints no active ingredient for things such as nasal strips.
        return ELIGIBLE_MEDICINE if p.ingredients else ASK
    return ELIGIBLE_SUPPLY if p.category in _SUPPLIES else ASK


class Need(BaseModel):
    key: str
    name: str
    category: str
    match: str


NEEDS = [
    Need(key="firstaid", name="First aid", category="First Aid", match=r"first aid kit"),
    Need(key="bandages", name="Bandages", category="First Aid", match=r"^adhesive bandages"),
    Need(key="pressure", name="Blood pressure monitor", category="Diagnostics",
         match=r"^blood pressure monitor"),
    Need(key="thermometer", name="Thermometer", category="Diagnostics", match=r"^thermometer,"),
    Need(key="pain", name="Pain and fever", category="Pain Relievers & Fever Reducers",
         match=r"^acetaminophen \(pain reliever"),
    Need(key="allergy", name="Allergies", category="Allergy", match=r"cetirizine|loratadine"),
    Need(key="cold", name="Coughs", category="Cold & Flu", match=r"cough"),
    Need(key="stomach", name="Heartburn", category="Antacids & Acid Reducers",
         match=r"famotidine|antacid"),
    Need(key="foot", name="Athlete's foot", category="Anti-fungal", match=r"foot"),
    Need(key="travel", name="Motion sickness", category="Motion Sickness", match=r"."),
]  # fmt: skip


class Pick(BaseModel):
    need: str
    sku: str
    name: str
    price_cents: int


class Plan(BaseModel):
    at_risk_cents: int  # lost at the plan's deadline if nothing is done
    picks: list[Pick]
    spent_cents: int
    left_cents: int  # the whole balance after these items
    still_at_risk_cents: int
    skipped: list[str]  # needs with no item, and why
    text: str


OTHER_USES = (
    "Copays, prescriptions, glasses, contact lenses and dental work count too. Check those before "
    "you buy things you don't need."
)


def plan(
    balance_cents: int,
    carryover_cents: int,
    needs: list[str],
    about_me: str,
    review: Callable[[list[str], str], str],
) -> Plan:
    """``review`` gives "ok", "ask" or "stop" for products together and for this person."""
    carry = min(max(carryover_cents, 0), CARRYOVER_CENTS)
    at_risk = max(0, balance_cents - carry)
    picks: list[Pick] = []
    skipped: list[str] = []
    spent = 0
    for need in (n for n in NEEDS if n.key in needs):
        item = _choose(need, [p.sku for p in picks], at_risk - spent, about_me, review)
        if isinstance(item, str):
            skipped.append(f"{need.name}: {item}")
            continue
        picks.append(
            Pick(need=need.name, sku=item.sku, name=item.name, price_cents=item.price_cents)
        )
        spent += item.price_cents
    still = at_risk - spent
    if not at_risk:
        text = "Nothing is at risk. Your whole balance fits in the amount your plan carries over."
    elif not picks:
        text = f"{format_cents(at_risk)} is at risk. Tick what you need and I'll suggest items."
    elif still:
        text = (
            f"These items use {format_cents(spent)}. {format_cents(still)} is still at risk. "
            f"{OTHER_USES}"
        )
    else:
        text = f"These items use {format_cents(spent)}, which covers everything at risk."
    return Plan(
        at_risk_cents=at_risk, picks=picks, spent_cents=spent, left_cents=balance_cents - spent,
        still_at_risk_cents=still, skipped=skipped, text=text,
    )  # fmt: skip


def _choose(
    need: Need,
    chosen: list[str],
    budget: int,
    about_me: str,
    review: Callable[[list[str], str], str],
) -> Listing | str:
    """The cheapest eligible item that passes the safety check with what is already picked."""
    rows = [
        p
        for p in get_products().offered
        if p.category == need.category
        and re.search(need.match, p.name, re.I)
        and rule(p).status == "eligible"
    ]
    rows.sort(key=lambda p: (p.price_cents, p.sku))
    if not rows:
        return "nothing in this shop fits."
    affordable = [p for p in rows if p.price_cents <= budget]
    if not affordable:
        return "it costs more than the amount at risk."
    for p in affordable:
        if review([*chosen, p.sku], about_me) == "ok":
            return p
    return "ask a pharmacist first, because of what you told me or what is already picked."
