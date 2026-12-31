"""A one-page supplement guide for a need such as sleep: what NIH says, then checked products.

    python -m src.studio.supplement_guide sleep --about "I take warfarin" --output guide.html

The finder picks the products and NIH's own words are quoted unchanged, so the page can't claim more
than its source. A critic reads the finished page against the data again. A person releases it.
"""

from __future__ import annotations

import argparse
import html
import re
import sys
from pathlib import Path

from pydantic import BaseModel

from src import tracing
from src.products import Listing, get_products
from src.studio.agents import PALETTE
from src.studio.renderer import _env
from src.supplements import finder
from src.supplements.models import get_guide

STATUS = "DRAFT. Not reviewed. Not for distribution."


class GuidePage(BaseModel):
    need: str
    html: str = ""
    skus: list[str] = []
    problems: list[str] = []  # empty: a person may review it
    refused: str = ""  # why there is no page


def purposes() -> list[tuple[str, str]]:
    return [(p.name, key) for key, p in get_guide().purposes.items()]


def _uses(p: Listing, purpose: str) -> str:
    """Names of the ingredients that are the reason this product is on the page."""
    guide = get_guide()
    names = [
        guide.ingredients[k].name
        for k in p.guide
        if any(u.purpose == purpose for u in guide.ingredients[k].uses)
    ]
    return ", ".join(names)


def make(purpose: str, about_me: str = "", limit: int = 4) -> GuidePage:
    guide, products = get_guide(), get_products()
    if purpose not in guide.purposes:
        raise ValueError(f"Not a need we cover: {purpose}")
    name = guide.purposes[purpose].name
    with tracing.span("supplement_guide", "agent", {"purpose": purpose}) as step:
        found = finder.find(name, about_me, use_model=False, limit=limit)
        if found.status != "ok" or not found.sources:
            return GuidePage(need=name, refused=found.text)
        items = [p for o in found.offers if (p := products.get(o.sku))]
        page = _env.get_template("supplement_guide.html.j2").render(
            need=name, status=STATUS, palette=PALETTE, found=found, items=items,
            grades=finder.GRADES, asks={o.sku: o.ask_first_if for o in found.offers},
            uses={p.sku: _uses(p, purpose) for p in items}, personal=bool(about_me.strip()),
        )  # fmt: skip
        problems = review(page, found, items)
        step.output = {"skus": [p.sku for p in items], "problems": problems}
    return GuidePage(need=name, html=page, skus=[p.sku for p in items], problems=problems)


def _text(page: str) -> str:
    return " ".join(html.unescape(re.sub(r"<style[\s\S]*?</style>|<[^>]+>", " ", page)).split())


def review(page: str, found: finder.Finding, items: list[Listing]) -> list[str]:
    """Compare the finished page with the data. Empty means a person may look at it."""
    guide, seen, out = get_guide(), _text(page), []
    real = {" ".join(u.quote.split()) for e in guide.ingredients.values() for u in e.uses}
    for s in found.sources:
        quote = " ".join(s.quote.split())
        if quote not in real or quote not in seen:
            out.append(f"The NIH text for {s.name} was changed or is missing.")
        if finder.GRADES[s.evidence] not in seen:
            out.append(f"The strength of the evidence for {s.name} is missing.")
    for p in items:
        if p.blocked or p.for_children:
            out.append(f"{p.sku} may not be offered.")
        for need in (p.name, p.price, *p.contains, p.warnings, p.california):
            if need and " ".join(need.split()) not in seen:
                out.append(f'{p.sku}: "{need[:50]}" is missing.')
    allowed = {p.price for p in items} | {p.per_serving for p in items}
    if wrong := set(re.findall(r"\$\d[\d,]*\.\d{2}", seen)) - allowed:
        out.append(f"A price has no source: {', '.join(sorted(wrong))}.")
    out += [f'"{t[:50]}" is missing.' for t in (finder.NOTICE, STATUS) if t not in seen]
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("purpose", choices=list(get_guide().purposes))
    parser.add_argument("--about", default="", help="medicines, conditions and allergies")
    parser.add_argument("--output", type=Path, default=Path("output/supplement-guide.html"))
    a = parser.parse_args()
    page = make(a.purpose, a.about)
    if page.refused:
        print(page.refused, file=sys.stderr)
        return 2
    a.output.parent.mkdir(parents=True, exist_ok=True)
    a.output.write_text(page.html, encoding="utf-8")
    print(f"{len(page.skus)} products. Written to {a.output}. {STATUS}")
    for problem in page.problems:
        print(f"  - {problem}")
    return 1 if page.problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
