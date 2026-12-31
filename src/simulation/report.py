"""The simulated day as one web page: rules, visits by hour, and every conversation."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from src.products import get_products
from src.simulation.day import CLOSE, OPEN, Day, clock

OUTCOMES = {  # in the fixed color order
    "ordered": "Ordered",
    "handed over": "Sent to a person",
    "answered": "Answered",
    "refused": "Refused for safety or rules",
}
_env = Environment(
    loader=FileSystemLoader(Path(__file__).with_name("templates")),
    autoescape=True, undefined=StrictUndefined, trim_blocks=True, lstrip_blocks=True,
)  # fmt: skip


def hours(day: Day) -> list[dict[str, object]]:
    rows = []
    for h in range((OPEN - 60) // 60, CLOSE // 60):
        found = Counter(v.outcome for v in day.visits if v.at // 60 == h)
        rows.append(
            {"label": clock(h * 60).replace(":00", ""), "total": sum(found.values()),
             "parts": [(k, found[k]) for k in OUTCOMES]}
        )  # fmt: skip
    return rows


def render(day: Day) -> str:
    rows = hours(day)
    counts = Counter(v.outcome for v in day.visits)
    timeline = sorted(
        [(v.at, 1, "visit", v) for v in day.visits] + [(e.at, 0, "event", e) for e in day.events],
        key=lambda r: r[:2],
    )
    return _env.get_template("day.html.j2").render(
        day=day, clock=clock, hours=rows, outcomes=OUTCOMES, counts=counts, timeline=timeline,
        top=max(r["total"] for r in rows), modules=sorted({v.module for v in day.visits}),
        name=lambda sku: get_products().items[sku].name,
        held=sum(not r.broken for r in day.rules),
    )  # fmt: skip
