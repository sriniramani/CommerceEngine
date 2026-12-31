"""What other stores showed for the same product, found by web search on one day.

These are references to compare with. They never become our price, and a missing label fact that a
web page mentions stays marked unconfirmed until a person checks it against the package.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

PATH = Path(__file__).resolve().parents[2] / "data" / "supplements" / "market.json"


class SeenPrice(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    sku: str = Field(pattern=r"^SUP-\d{4}$")
    seller: str
    price_cents: int = Field(gt=0)
    size: str
    url: str = Field(pattern=r"^https://")
    read_from: Literal["page", "search result"]


class UnconfirmedFact(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    sku: str = Field(pattern=r"^SUP-\d{4}$")
    field: str
    says: str
    url: str = Field(pattern=r"^https://")
    quote: str


class Market(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    read_on: str
    note: str
    prices: list[SeenPrice]
    unconfirmed_facts: list[UnconfirmedFact]

    def seen(self, sku: str) -> list[SeenPrice]:
        """The other stores' prices for one item, lowest first."""
        return sorted((p for p in self.prices if p.sku == sku), key=lambda p: p.price_cents)

    def unconfirmed(self, sku: str) -> list[UnconfirmedFact]:
        return [f for f in self.unconfirmed_facts if f.sku == sku]


@lru_cache(maxsize=1)
def get_market() -> Market:
    return Market.model_validate_json(PATH.read_text(encoding="utf-8"))
