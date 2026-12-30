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

    @property
    def price(self) -> str:
        return format_cents(self.price_cents)

    @property
    def label_url(self) -> str:
        return f"https://dsld.od.nih.gov/label/{self.label_id}"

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

    def over_limit(self, product: Supplement) -> list[str]:
        """Nutrients above the adult daily limit in one serving."""
        over = []
        for name, limit in self.limits.items():
            for i in product.ingredients:
                if not re.match(rf"{name}(?![a-z0-9])", i.name, re.I):
                    continue
                unit = i.unit.lower().split(" ")[0]
                scale = {"mg": 1, "mcg": 0.001, "g": 1000}.get(unit)
                if unit == "iu" and name == "Vitamin D":
                    scale = 0.000025
                amount = re.sub(r"[^\d.]", "", i.amount)
                if scale and amount and float(amount) * scale > limit * 1.001:
                    over.append(i.name)
        return list(dict.fromkeys(over))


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
