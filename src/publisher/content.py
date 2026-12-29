"""Search text, questions and answers, and sales copy, built only from catalog facts."""

from __future__ import annotations

from dataclasses import dataclass

from src.catalog.store import Catalog
from src.publisher.items import Item
from src.safety import california, faa

LABEL_LINE = "Read and follow the label on the package."
_BASIS = {
    "printed": "The booklet prints this.",
    "inferred": "We worked this out from the product name and strength. Check the label.",
    "uncertain": "",
    "unknown": "",
    "none": "",
}


@dataclass(frozen=True)
class Answer:
    question: str
    answer: str
    own_site_only: bool = False  # plan, price and flying answers stay off marketplaces


@dataclass(frozen=True)
class Copy:
    title: str
    meta: str
    heading: str
    description: str
    bullets: list[str]
    answers: list[Answer]
    concerns: list[Answer]


def _ingredients(item: Item) -> str:
    if item.contents.basis == "none":
        return f"{item.contents.text}."
    text = item.contents.text.rstrip(".")
    return f"Active ingredient{'s' if len(item.contents.names) > 1 else ''}: {text}."


def write(item: Item, catalog: Catalog) -> Copy:
    p, d = item.product, catalog.data
    size = ", ".join(x for x in (p.strength, p.packaging) if x)
    description = " ".join(x for x in (f"{p.label}.", _ingredients(item), LABEL_LINE) if x)
    bullets = [
        _ingredients(item),
        *([f"Strength: {p.strength}."] if p.strength else []),
        *([f"Package: {p.packaging}."] if p.packaging else []),
        LABEL_LINE,
    ]
    return Copy(
        title=f"{p.label} | {d.brand} OTC item {p.item_number}",
        meta=f"{p.label}. Item {p.item_number} in the {d.brand} {d.plan_year} OTC catalog, "
        f"{p.price}. {_ingredients(item)}",
        heading=p.name,
        description=description,
        bullets=bullets,
        answers=_answers(item, catalog, size),
        concerns=[
            Answer(
                "Can I find it for less in a store?",
                catalog.fact("fact:shipping").quote,
                own_site_only=True,
            ),
            Answer(
                "Is it right for me?",
                "Ask your doctor or pharmacist, above all if you take other medicines, are "
                "pregnant or have a health condition.",
            ),
        ],
    )


def _answers(item: Item, catalog: Catalog, size: str) -> list[Answer]:
    p, c, d = item.product, item.contents, catalog.data
    out = [
        Answer(
            "Is it a medicine?" if c.basis == "none" else f"What is in {p.name}?",
            " ".join(x for x in (_ingredients(item), _BASIS[c.basis]) if x),
        )
    ]
    if size:
        out.append(Answer("What size is it?", f"{size}."))
    out.append(
        Answer(
            "How much does it cost?",
            f"The {d.brand} {d.plan_year} OTC catalog lists it at {p.price}. "
            f"{catalog.fact('fact:price_change').quote}",
            own_site_only=True,
        )
    )
    if p.dual_purpose:
        quote = catalog.fact("fact:dual_purpose").quote
        out.append(Answer("Do I need my doctor's recommendation?", quote, own_site_only=True))
    if p.part_b_d:
        quote = catalog.fact("fact:part_b_d").quote
        out.append(Answer("What if Medicare Part B or D covers it?", quote, own_site_only=True))
    if c.basis != "none":
        fly = faa.check_contents(c).rationale
        flying = f"{fly} Source: {faa.SOURCE}."
        out.append(Answer("Can a pilot fly after using it?", flying, own_site_only=True))
    if california.adults_only(c):
        out.append(Answer("Can someone under 18 buy it in California?", california.AGE_NOTICE))
    return out
