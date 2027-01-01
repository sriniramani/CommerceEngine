"""Supplement records: a store's price and photo joined to the label NIH holds for that barcode."""

from __future__ import annotations

import os
import re
from functools import cached_property, lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from src.catalog.models import format_cents

DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "supplements"
Evidence = Literal["nutrient", "some", "unclear", "not_shown"]


class LabelIngredient(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    amount: str = ""
    unit: str = ""
    daily_value: str = ""

    @property
    def text(self) -> str:
        if self.unit and not self.amount:
            return f"{self.name} (amount not listed)"
        return f"{self.name} {self.amount} {self.unit}".strip()


class Supplement(BaseModel):
    model_config = ConfigDict(frozen=True)

    sku: str = Field(pattern=r"^SUP-\d{4}$")
    name: str
    brand: str
    form: str = ""
    size: str = ""
    price_cents: int = Field(gt=0)
    price_date: str  # the day the store's page was read
    in_stock: bool  # what the store's page said on that day
    store: str
    store_best_seller: bool = False  # in the store's own best-seller collection
    product_url: str
    image_url: str
    barcode: str
    label_id: str  # NIH Dietary Supplement Label Database
    asin: str | None = None  # filled only from your own Amazon data, matched by barcode
    serving_size: str = ""
    ingredients: list[LabelIngredient]
    other_ingredients: str = ""
    suggested_use: str = ""
    precautions: str = ""
    label_claims: list[str] = Field(default_factory=list)  # the maker's words, not NIH's
    label_marks: list[str] = Field(default_factory=list)  # seals and diet statements as printed
    guide: list[str] = Field(default_factory=list)  # keys in guide.yaml found on the label
    for_children: bool = False
    rating: float | None = None  # stars out of 5 on the store's own page, for all sizes together
    reviews: int = 0
    store_warning: str = ""  # a California warning on the store page
    filled: dict[str, str] = Field(default_factory=dict)  # facts not from NIH, and their source
    not_stated: list[str] = Field(default_factory=list)  # printed by neither NIH nor the store

    @property
    def price(self) -> str:
        return format_cents(self.price_cents)

    @property
    def label_url(self) -> str:
        return f"https://dsld.od.nih.gov/label/{self.label_id}"

    @property
    def description(self) -> str:
        """Plain facts from the label. The maker's advertising is not repeated."""
        named = ", ".join(i.text for i in self.ingredients[:3])
        more = len(self.ingredients) - 3
        named += f" and {more} more" if more > 0 else ""
        kind = self.form or "Supplement"
        return f"{kind} with {named}. {self.size}. Serving: {self.serving_size}."

    @property
    def title(self) -> str:
        """Brand and name, without saying the brand twice."""
        plain = re.sub(r"\W", "", self.name.lower())
        repeated = plain.startswith(re.sub(r"\W", "", self.brand.lower()))
        return self.name if repeated else f"{self.brand} {self.name}"


class Use(BaseModel):
    purpose: str
    evidence: Evidence
    quote: str


class GuideEntry(BaseModel):
    name: str
    match: list[str]
    url: str
    uses: list[Use]
    risks: list[str]
    caution: list[str]


class Purpose(BaseModel):
    name: str
    words: str


class People(BaseModel):
    name: str  # finishes the sentence "someone who ..."
    words: str  # pattern for what a person writes
    about: str  # pattern for the NIH sentence to show


class Guide(BaseModel):
    purposes: dict[str, Purpose]
    people: dict[str, People]
    ingredients: dict[str, GuideEntry]
    limits: dict[str, float]  # most an adult should take in a day, in mg
    also: dict[str, str] = {}  # other names a label uses for a nutrient with a limit

    def limited(self, ingredient: str) -> str:
        """The nutrient with a limit that this label name stands for, or ""."""
        for name in self.limits:
            other = f"|{self.also[name]}" if name in self.also else ""
            if re.match(rf"(?:{name}(?![a-z0-9]){other})", ingredient, re.I):
                return name
        return ""

    def amounts(self, product: Supplement) -> dict[str, float | None]:
        """What one serving holds of each nutrient that has a limit, in mg. None: not readable.

        A label may also give the weight of the whole compound: 400 mg of magnesium glycinate
        holds 60 mg of magnesium. The nutrient's own line counts, if it has a daily value."""
        found: dict[str, float | None] = {}
        own: dict[str, float | None] = {}
        for i in product.ingredients:
            if name := self.limited(i.name):
                mg = in_mg(name, i.amount, i.unit)
                found[name] = _more(found.get(name), mg)
                if mg and i.daily_value and i.name.strip().lower() == name.lower():
                    own[name] = _more(own.get(name), mg)
        return found | own

    def over_limit(self, product: Supplement) -> list[str]:
        """Nutrients above the adult daily limit in one serving."""
        amounts = self.amounts(product)
        return [n for n, mg in amounts.items() if mg is not None and above(mg, self.limits[n])]


def _more(a: float | None, b: float | None) -> float | None:
    """The larger one. A label can list a nutrient twice: as a total and as a part of it."""
    return b if a is None else a if b is None else max(a, b)


def above(mg: float, limit: float) -> bool:
    return mg > limit * 1.001  # leaves room for rounding on the label


def in_mg(nutrient: str, amount: str, unit: str) -> float | None:
    """None if the amount can't be read. IU is used for vitamin D only: for vitamins A and E the
    answer depends on the form, which a label may not say."""
    unit = unit.lower().split(" ")[0]
    scale = {"mg": 1, "mcg": 0.001, "g": 1000}.get(unit)
    if unit == "iu" and nutrient == "Vitamin D":
        scale = 0.000025
    digits = re.sub(r"[^\d.]", "", amount)
    return float(digits) * scale if scale and digits.strip(".") else None


class Inventory(BaseModel):
    built: str
    note: str
    products: list[Supplement]

    @cached_property
    def _by_sku(self) -> dict[str, Supplement]:
        return {p.sku: p for p in self.products}

    def get(self, sku: str) -> Supplement | None:
        return self._by_sku.get(sku.strip().upper())


def load_guide(path: Path | None = None) -> Guide:
    text = (path or DATA_DIR / "guide.yaml").read_text(encoding="utf-8")
    return Guide.model_validate(yaml.safe_load(text))


@lru_cache(maxsize=1)
def get_guide() -> Guide:
    return load_guide()


@lru_cache(maxsize=1)
def get_inventory() -> Inventory:
    path = os.environ.get("SUPPLEMENTS_PATH") or DATA_DIR / "supplements.json"
    return Inventory.model_validate_json(Path(path).read_text(encoding="utf-8"))
