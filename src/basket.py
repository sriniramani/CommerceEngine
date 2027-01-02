"""Check products together: a basket can be unsafe when every item in it is fine alone.

Fixed rules, over both product lists at once:

1. Add up one serving of each product for every nutrient with an adult daily limit.
2. Look for the same herb or hormone twice, such as two melatonin products.
3. Compare each supplement with the medicines in the basket and with what the person told us.

``stop`` means do not sell these together. ``ask`` means a pharmacist has to look first. ``ok``
means only that these rules found nothing.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Literal

from pydantic import BaseModel, Field

from src import tracing
from src.catalog.store import get_catalog
from src.products import Listing, get_products, listed
from src.safety import guard
from src.safety.intake import apply, read_profile
from src.safety.registry import get_registry
from src.safety.schemas import MemberProfile
from src.supplements import finder
from src.supplements.graph import (
    IDISK,
    NihLink,
    get_graph,
    listed_interaction,
    names,
    settings,
    taking,
)
from src.supplements.models import above, get_guide, get_inventory

NOTE = (
    "This adds one serving of each product a day. It can't count food, products you did not "
    "name, or amounts a label leaves out."
)
_SEDATING = re.compile(r"diphenhydramine|doxylamine", re.I)
_NOT_READ = "The booklet doesn't print"


class Problem(BaseModel):
    kind: Literal["not_sold", "limit", "allergy", "twice", "medicine", "person"]
    level: Literal["stop", "ask"]
    text: str
    skus: list[str]
    quote: str = ""  # NIH's words
    url: str = ""


class Total(BaseModel):
    nutrient: str
    mg: float
    limit_mg: float
    skus: list[str]


class Basket(BaseModel):
    verdict: Literal["ok", "ask", "stop"]
    problems: list[Problem] = Field(default_factory=list)
    totals: list[Total] = Field(default_factory=list)
    uncounted: list[str] = Field(default_factory=list)  # items with an amount we can't read
    note: str = NOTE


def in_units(mg: float) -> str:
    return f"{mg * 1000:,.0f} mcg" if mg < 1 else f"{mg:,.4g} mg"


def _totals(items: list[Listing]) -> tuple[list[Total], list[Problem]]:
    guide, totals, found = get_guide(), [], []
    for name, limit in guide.limits.items():
        having = [p for p in items if name in p.amounts]
        known = [p for p in having if p.amounts[name] is not None]
        mg = sum(p.amounts[name] or 0 for p in known)
        if known:
            totals.append(Total(nutrient=name, mg=mg, limit_mg=limit, skus=[p.sku for p in known]))
        if len(known) > 1 and above(mg, limit):
            text = (
                f"{_names(known)} add up to {in_units(mg)} of {listed([name])} a day. The adult "
                f"limit is {in_units(limit)}."
            )
            found.append(
                Problem(kind="limit", level="stop", text=text, skus=[p.sku for p in known])
            )
        elif len(having) > 1 and len(known) < len(having):
            text = (
                f"{_names(having)} {_all(having)} contain {listed([name])}, and I can't read "
                "every amount."
            )
            found.append(
                Problem(kind="limit", level="ask", text=text, skus=[p.sku for p in having])
            )
    return totals, found


def _all(items: list[Listing]) -> str:
    return "both" if len(items) == 2 else "all"


def _names(items: list[Listing]) -> str:
    names = [p.name for p in items]
    return " and ".join(names) if len(names) < 3 else ", ".join(names[:-1]) + f" and {names[-1]}"


def _twice(items: list[Listing]) -> list[Problem]:
    guide, found = get_guide(), []
    for key, entry in guide.ingredients.items():
        if entry.name.startswith("Vitamin") or any(u.evidence == "nutrient" for u in entry.uses):
            continue  # vitamins and minerals are added up instead
        having = [p for p in items if key in p.guide]
        if len(having) > 1:
            text = f"{_names(having)} {_all(having)} contain {entry.name}."
            found.append(
                Problem(kind="twice", level="ask", text=text, skus=[p.sku for p in having])
            )
    return found


def _cautions(
    items: list[Listing], flags: set[str], kind: Literal["medicine", "person"], who: str
) -> list[Problem]:
    """NIH's own warnings for supplements in the basket, for these flags."""
    guide, found = get_guide(), []
    for p in items:
        for key in p.guide:
            entry = guide.ingredients[key]
            if hit := [f for f in guide.people if f in flags & set(entry.caution)]:
                why = who or f"someone who {guide.people[hit[0]].name}"
                quote = finder.stated(entry, hit[0], guide)
                text = (
                    f"NIH has a warning about {entry.name} for {why}." if quote
                    else f"As a precaution, ask first about {entry.name} for {why}."
                )  # fmt: skip
                if same := next((x for x in found if x.text == text), None):
                    same.skus.append(p.sku)
                    continue
                found.append(
                    Problem(
                        kind=kind, level="ask", skus=[p.sku],
                        text=text,
                        quote=quote, url=entry.url,
                    )
                )  # fmt: skip
    return found


def _listed(
    items: list[Listing], text: str, kind: Literal["medicine", "person"], who: str
) -> list[Problem]:
    """Interactions NIH or iDISK lists for supplements here. The guide's warnings come first."""
    groups, contents, found = taking(text), get_graph().contents, []
    for p in items:
        for key in contents.get(p.sku, ()) if groups else ():
            hit = listed_interaction(key, groups, text)
            if hit and hit[1]:
                group = who or settings().medicines[hit[0].to].name
                row, name = hit[0], names()[key][0]
                said = (
                    f"NIH warns about taking {name} with {group}." if isinstance(row, NihLink)
                    else f"iDISK lists an interaction between {name} and {group}."
                )  # fmt: skip
                if same := next((x for x in found if x.text == said), None):
                    same.skus.append(p.sku)
                    continue
                quote, url = (row.quote, row.url) if isinstance(row, NihLink) else ("", IDISK)
                found.append(Problem(kind=kind, level="ask", text=said, skus=[p.sku],
                                     quote=quote, url=url))  # fmt: skip
    return found


def _beyond(nih: list[Problem], listed: list[Problem]) -> list[Problem]:
    """What the list adds: supplements NIH has not already warned about here."""
    known = {s for p in nih for s in p.skus}
    return [p for p in listed if not set(p.skus) <= known]


def _medicines(items: list[Listing]) -> list[Problem]:
    """Supplements next to a medicine in the same basket."""
    registry, guide = get_registry(get_catalog()), get_guide()
    found: list[Problem] = []
    for p in items:
        if p.supplement or not p.ingredients or registry.contents(p.sku).topical:
            continue
        text = " ".join(p.ingredients)
        flags = {k for k, who in guide.people.items() if re.search(who.words, text, re.I)}
        flags |= {"sedative"} if _SEDATING.search(text) else set()
        nih = _cautions(items, flags, "medicine", f"people who take {p.name}")
        for problem in nih + _beyond(nih, _listed(items, text, "medicine", p.name)):
            problem.skus.append(p.sku)
            found.append(problem)
    return found


def _person(items: list[Listing], about_me: str) -> list[Problem]:
    guide, skus = get_guide(), [p.sku for p in items]
    if stop := finder.stop(about_me, guide):
        return [Problem(kind="person", level="stop", text=stop.text, skus=skus)]
    person = finder.read_person(finder.as_sentence(about_me), guide)
    found = _cautions(items, person.flags, "person", "")
    found += _beyond(found, _listed(items, person.said, "person", ""))
    for p in items:
        label = get_inventory().get(p.sku)
        if label and (allergen := finder.allergen(label, person)):
            word = allergen.removesuffix("_allergy")
            text = f"The label of {p.name} names {word}, which you are allergic to."
            found.append(Problem(kind="allergy", level="stop", text=text, skus=[p.sku]))
    if person.unknown and any(p.supplement for p in items):
        text = f"I can't check {' or '.join(person.unknown)} against these supplements."
        found.append(Problem(kind="person", level="ask", text=text, skus=skus))
    return found


def _booklet(items: list[Listing], about_me: str) -> list[Problem]:
    """The catalog's own safety check, which knows medicines better than the NIH guide does."""
    cart = {p.sku: 1 for p in items if p.source == "catalog"}
    if not cart:
        return []
    registry, profile = get_registry(get_catalog()), MemberProfile()
    if about_me:
        apply(profile, read_profile(finder.as_sentence(about_me), registry)[0])
    result = guard.check_cart(cart, profile, registry)
    found = [
        Problem(kind="allergy", level="stop", text=f"Allergy: {c}.", skus=list(cart))
        for c in result.allergy_conflicts
    ]
    level: Literal["stop", "ask"] = "stop" if result.apap_limit_exceeded else "ask"
    return found + [
        Problem(kind="medicine", level=level, text=w.replace("*", ""), skus=list(cart))
        for w in result.warnings
        if not w.startswith(_NOT_READ)
    ]


def check(skus: Iterable[str], about_me: str = "") -> Basket:
    """Check these products together. Raises KeyError for a number we don't hold."""
    products, items = get_products(), []
    for sku in dict.fromkeys(s.strip().upper() for s in skus):
        if (item := products.get(sku)) is None:
            raise KeyError(sku)
        items.append(item)
    with tracing.span("basket.check", "tool", {"skus": [p.sku for p in items]}) as step:
        problems = [
            Problem(kind="not_sold", level="stop", text=f"{p.name}: {p.blocked}", skus=[p.sku])
            for p in items if p.blocked
        ]  # fmt: skip
        totals, limits = _totals(items)
        problems += limits + _twice(items) + _medicines(items)
        problems += _booklet(items, about_me)
        if about_me.strip():
            problems += _person(items, about_me[:500])
        levels = {p.level for p in problems}
        basket = Basket(
            verdict="stop" if "stop" in levels else "ask" if levels else "ok",
            problems=problems,
            totals=totals,
            uncounted=[
                p.sku for p in items
                if p.supplement and (None in p.amounts.values() or not (p.guide or p.contains))
            ],
        )  # fmt: skip
        step.output = {"verdict": basket.verdict, "kinds": sorted({p.kind for p in problems})}
    return basket
