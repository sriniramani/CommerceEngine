"""One list of every product we hold, whichever file it comes from. Every module reads this one.

The HealthSpring catalog gives an item's name, strength and price. The supplement inventory also
gives its label. ``blocked`` says in plain words why a product may not be offered, so no module has
to work that out again.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Literal

from pydantic import BaseModel, ConfigDict

from src.catalog.models import Product, format_cents
from src.catalog.store import get_catalog
from src.safety import california
from src.safety.registry import get_registry
from src.supplements import finder
from src.supplements.models import Supplement, above, get_guide, get_inventory, in_mg
from src.supplements.updates import held

_PIECES = (
    r"capsules?|caps|vegcaps?|tablets?|caplets?|soft ?gels?|gumm\w*|chewables?|lozenges?|chews?"
)


class Listing(BaseModel):
    model_config = ConfigDict(frozen=True)

    sku: str  # a catalog item number, or SUP- and four digits
    name: str
    brand: str
    source: Literal["catalog", "supplements"]
    category: str
    price_cents: int
    size: str = ""
    in_stock: bool = True  # the catalog doesn't say, so its items count as in stock
    supplement: bool = False
    for_children: bool = False
    allowance: bool = False  # part of the HealthSpring OTC benefit
    ingredients: tuple[str, ...] = ()  # names only
    contains: tuple[str, ...] = ()  # names and amounts, as printed
    amounts: dict[str, float | None] = {}  # mg in one serving of each nutrient with a limit
    guide: tuple[str, ...] = ()  # ingredients that have an NIH entry
    servings: float | None = None  # servings in the package
    directions: str = ""
    warnings: str = ""
    california: str = ""
    claims: tuple[str, ...] = ()
    marks: tuple[str, ...] = ()
    rating: float | None = None
    reviews: int = 0
    barcode: str = ""
    image_url: str = ""
    page_url: str = ""
    label_url: str = ""
    over: tuple[str, ...] = ()  # nutrients above the adult daily limit in one serving

    @property
    def blocked(self) -> str:
        """Why it may not be offered, or "". Asked each time, so a new recall counts at once."""
        if self.sku in held():
            return "An FDA recall may cover it."
        if self.over:
            names = listed(list(self.over))
            return f"One serving is above the adult daily limit for {names}."
        return ""

    @property
    def price(self) -> str:
        return format_cents(self.price_cents)

    @property
    def per_serving(self) -> str:
        """Price of one serving, or "" if the package doesn't tell us how many it holds."""
        return f"${self.price_cents / 100 / self.servings:.2f}" if self.servings else ""


def servings(size: str, serving: str) -> float | None:
    """Servings in a package of pieces. Powders and liquids give None: a scoop is not exact."""
    many = re.search(
        rf"(?:(\d+) packs? of )?(\d[\d,]*) (?:[A-Za-z-]+ )*(?:{_PIECES})\b", size, re.I
    )
    each = re.match(rf"(\d+) (?:[A-Za-z-]+ )*(?:{_PIECES})\b", serving, re.I)
    if not many or not each or not int(each[1]):
        return None
    return int(many[1] or 1) * int(many[2].replace(",", "")) / int(each[1])


def _catalog_amounts(p: Product) -> dict[str, float | None]:
    """The booklet's strength, read only where it is clear which nutrient it belongs to."""
    guide = get_guide()
    parts = re.split(r" ?[+/] ?", re.sub(r"\([^)]*\)", "", p.name))
    strengths = [s.strip() for s in p.strength.split("/")] if p.strength else []
    found: dict[str, float | None] = {}
    for n, part in enumerate(parts):
        said = re.sub(r"\b([A-Z])-?(\d)", r"\1\2", part)
        words = said.split()
        for name in {guide.limited(" ".join(words[k:])) for k in range(len(words))} - {""}:
            m = re.fullmatch(r"([\d,.]+) ?(\w+)", strengths[n]) if n < len(strengths) else None
            found[name] = in_mg(name, m[1], m[2]) if m and len(parts) == len(strengths) else None
    if re.search(r"\biron\b", p.name, re.I):
        found["Iron"] = None  # the strength is the weight of the iron salt, not of the iron
    return found


def listed(nutrients: list[str]) -> str:
    """Names as they read inside a sentence: "zinc", but "vitamin D"."""
    return ", ".join(n[0].lower() + n[1:] if n.startswith("V") else n.lower() for n in nutrients)


def _over(amounts: dict[str, float | None]) -> tuple[str, ...]:
    limits = get_guide().limits
    return tuple(n for n, mg in amounts.items() if mg is not None and above(mg, limits[n]))


def from_supplement(p: Supplement) -> Listing:
    amounts = get_guide().amounts(p)
    return Listing(
        sku=p.sku, name=p.title, brand=p.brand, source="supplements",
        category=p.form or "Supplement", price_cents=p.price_cents, size=p.size,
        in_stock=p.in_stock, supplement=True, for_children=p.for_children,
        ingredients=tuple(i.name for i in p.ingredients),
        contains=tuple(i.text for i in p.ingredients), amounts=amounts, guide=tuple(p.guide),
        servings=servings(p.size, p.serving_size), directions=p.suggested_use,
        warnings=p.precautions, california=p.store_warning, claims=tuple(p.label_claims),
        marks=tuple(p.label_marks), rating=p.rating, reviews=p.reviews, barcode=p.barcode,
        image_url=p.image_url, page_url=p.product_url, label_url=p.label_url,
        over=_over(amounts),
    )  # fmt: skip


def from_catalog(p: Product) -> Listing:
    contents = get_registry(get_catalog()).contents(p.item_number)
    amounts = _catalog_amounts(p) if contents.supplement else {}
    keys = finder.named_ingredients(p.name.lower(), get_guide()) if contents.supplement else []
    return Listing(
        sku=p.item_number, name=f"{p.name} {p.strength}".strip(), brand=get_catalog().data.brand,
        source="catalog", category=p.category, price_cents=p.price_cents, size=p.packaging,
        supplement=contents.supplement, for_children=p.for_children, allowance=True,
        ingredients=tuple(contents.names), contains=tuple(contents.names), amounts=amounts,
        guide=tuple(keys), california=california.warning_text(contents),
        over=_over(amounts),
    )  # fmt: skip


class Products:
    def __init__(self) -> None:
        rows = [from_supplement(p) for p in get_inventory().products]
        rows += [from_catalog(p) for p in get_catalog().products]
        self.items = {p.sku: p for p in rows}

    def get(self, sku: str) -> Listing | None:
        return self.items.get(sku.strip().upper())

    @property
    def offered(self) -> list[Listing]:
        """What may be suggested to an adult. The medicine checks still come after this."""
        return [p for p in self.items.values() if not (p.blocked or p.for_children) and p.in_stock]

    def cheaper(self, sku: str, limit: int = 3) -> list[Listing]:
        """Offered products with the same single ingredient in about the same amount, that cost
        less for each serving."""
        this = self.get(sku)
        mine = _single(this) if this else None
        if this is None or mine is None or not this.servings:
            return []
        rows = []
        for p in self.offered:
            other = _single(p) if p.sku != this.sku and p.servings else None
            if other and other[0] == mine[0] and 0.8 <= other[1] / mine[1] <= 1.25:
                rows.append((p.price_cents / (p.servings or 1), p.sku, p))
        price = this.price_cents / this.servings
        return [p for each, _, p in sorted(rows, key=lambda r: r[:2]) if each < price * 0.95][
            :limit
        ]


def _single(p: Listing) -> tuple[str, float] | None:
    """The NIH entry and amount of a product with exactly one active ingredient."""
    if len(p.contains) != 1 or len(p.guide) != 1:
        return None
    m = re.search(r"([\d,.]+) (mg|mcg|g)\b", p.contains[0].removeprefix(p.ingredients[0]), re.I)
    mg = in_mg("", m[1], m[2]) if m else None
    # The ingredient name keeps two forms, such as ubiquinol and CoQ10, apart.
    return (f"{p.guide[0]}:{p.ingredients[0].lower()}", mg) if mg else None


@lru_cache(maxsize=1)
def get_products() -> Products:
    return Products()
