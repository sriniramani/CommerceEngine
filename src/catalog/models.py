"""Typed records for an OTC benefit catalog (the single source of truth)."""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, Field


class Product(BaseModel):
    model_config = ConfigDict(frozen=True)

    item_number: str = Field(pattern=r"^\d{4}$")
    category: str
    name: str
    strength: str = ""
    packaging: str = ""
    price_cents: int = Field(gt=0)
    part_b_d: bool = False  # printed with "*": may be covered under Medicare Part B or D
    dual_purpose: bool = False  # printed with "‡": needs a physician recommendation
    page: int

    @property
    def ref_id(self) -> str:
        return f"item:{self.item_number}"

    @property
    def price(self) -> str:
        return format_cents(self.price_cents)

    @property
    def label(self) -> str:
        """Full display name, e.g. ``Cetirizine HCL (Allergy Tablets), 10 mg, 45 ct``."""
        return ", ".join(part for part in (self.name, self.strength, self.packaging) if part)

    @property
    def for_children(self) -> bool:
        return bool(re.search(r"\b(?:child|children|infants?|kids|pediatric)\b", self.name.lower()))

    @property
    def quote(self) -> str:
        """The catalog row as one line, used as citation evidence."""
        return f"{self.item_number} {self.label} {self.price}"


class Fact(BaseModel):
    """A benefit rule quoted word for word from the booklet."""

    model_config = ConfigDict(frozen=True)

    ref_id: str
    topic: str
    page: int
    quote: str


class CatalogData(BaseModel):
    brand: str
    program: str
    plan_year: int
    source_doc: str
    source_sha256: str
    source_material_id: str
    phone: str
    tty: str
    hours: str
    website: str
    mail_address: str
    facts: list[Fact]
    products: list[Product]


def format_cents(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    return f"{sign}${abs(cents) // 100:,}.{abs(cents) % 100:02d}"
