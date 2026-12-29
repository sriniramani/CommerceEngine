"""One record per product, from the catalog plus facts only the seller knows.

The booklet has no barcodes, maker names, costs or stock. They come from the seller's file or
stay missing. Nothing here fills a gap with a guess. For a demo you can ask for mock barcodes. They
use the prefix GS1 keeps for examples, and an item with mock facts is never ready to sell.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from src.catalog.models import Product
from src.safety import california
from src.safety.registry import Contents, Registry


@lru_cache(maxsize=1)
def config() -> dict[str, Any]:
    return yaml.safe_load(Path(__file__).with_name("publisher.yaml").read_text(encoding="utf-8"))


def dollars(cents: int) -> str:
    return f"{cents // 100}.{cents % 100:02d}"


MOCK_PREFIX = "952"  # GS1 keeps 952 for examples, so it never belongs to a real product
MOCK_NEED = "real values in place of the mock ones"


def check_digit(body: str) -> str:
    total = sum(int(d) * (3 if n % 2 == 0 else 1) for n, d in enumerate(reversed(body)))
    return str(-total % 10)


def mock_gtin(item_number: str) -> str:
    body = f"{MOCK_PREFIX}{item_number:0>9}"
    return body + check_digit(body)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SellerInfo(_Strict):
    may_sell: bool = False
    mock: bool = False  # demo values: the item can be drafted but never sold
    price_cents: int | None = Field(default=None, gt=0)
    cost_cents: int | None = Field(default=None, gt=0)
    fee_cents: int | None = Field(default=None, ge=0)
    conversion_rate: float | None = Field(default=None, gt=0, le=1)
    gtin: str | None = None
    mpn: str | None = None
    brand: str | None = None
    asin: str | None = Field(default=None, pattern=r"^[A-Z0-9]{10}$")
    product_type: str | None = Field(default=None, pattern=r"^[A-Z0-9_]+$")
    page_url: str | None = Field(default=None, pattern=r"^https://")
    image_url: str | None = Field(default=None, pattern=r"^https://")
    availability: Literal["in_stock", "out_of_stock"] | None = None

    @field_validator("gtin")
    @classmethod
    def _check_digit(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not (value.isascii() and value.isdigit() and len(value) in (8, 12, 13, 14)):
            raise ValueError("a GTIN has 8, 12, 13 or 14 digits")
        if check_digit(value[:-1]) != value[-1]:
            raise ValueError("the GTIN's last digit doesn't match the others")
        return value

    @model_validator(mode="after")
    def _examples_are_mock(self) -> SellerInfo:
        if self.gtin and self.gtin.zfill(14)[1:].startswith(MOCK_PREFIX):
            self.mock = True
        return self

    def with_mock_gtin(self, item_number: str) -> SellerInfo:
        """A real barcode is always kept."""
        if self.gtin:
            return self
        return self.model_copy(update={"gtin": mock_gtin(item_number), "mock": True})


class Competitor(_Strict):
    name: str
    price_cents: int = Field(gt=0)
    review_score: float | None = Field(default=None, ge=1, le=5)


class MarketIntel(_Strict):
    """What Amazon shows for a product. An empty field means nobody has told us."""

    source: str = Field(min_length=3)
    as_of: date
    simulated: bool = False
    competitors: list[Competitor] = Field(default_factory=list, max_length=10)
    asin: str | None = None
    buy_box_cents: int | None = Field(default=None, gt=0)
    lowest_fba_cents: int | None = Field(default=None, gt=0)
    category_average_cents: int | None = Field(default=None, gt=0)
    best_seller_rank: int | None = Field(default=None, gt=0)
    top_keywords: list[str] = Field(default_factory=list, max_length=20)
    review_score: float | None = Field(default=None, ge=1, le=5)
    buyer_complaints: list[str] = Field(default_factory=list, max_length=20)


@dataclass(frozen=True)
class Item:
    product: Product
    contents: Contents
    seller: SellerInfo
    market: MarketIntel | None = None

    @property
    def number(self) -> str:
        return self.product.item_number

    @property
    def warnings(self) -> list[str]:
        text = california.warning_text(self.contents)
        return [*([f"WARNING: {text}"] if text else []), *california.notices(self.contents)]

    def missing(self, needs: list[str]) -> list[str]:
        """What is still needed, in plain words."""
        return [
            config()["needs"][n] for n in needs if getattr(self.seller, n) in (None, False)
        ]

    def manifest(self) -> dict[str, Any]:
        p = self.product
        return {
            "sku": p.item_number,
            "mock_values": self.seller.mock,
            "gtin": self.seller.gtin,
            "mpn": self.seller.mpn,
            "brand": self.seller.brand,
            "name": p.name,
            "category": p.category,
            "strength": p.strength or None,
            "packaging": p.packaging or None,
            "catalog_price": {"amount": dollars(p.price_cents), "currency": "USD"},
            "selling_price_cents": self.seller.price_cents,
            "active_ingredients": self.contents.names,
            "ingredient_basis": self.contents.basis,
            "flags": {
                "part_b_or_d": p.part_b_d,
                "needs_physician_recommendation": p.dual_purpose,
                "california_adults_only": california.adults_only(self.contents),
                "proposition_65": bool(california.warning_text(self.contents)),
            },
            "booklet_page": p.page,
        }


class UnknownItemError(ValueError):
    """An item number that isn't in the catalog."""


def load_items(
    numbers: list[str],
    registry: Registry,
    seller: dict[str, SellerInfo] | None = None,
    market: dict[str, MarketIntel] | None = None,
    mock_barcodes: bool = False,
) -> list[Item]:
    numbers = list(dict.fromkeys(numbers))
    if not 1 <= len(numbers) <= config()["max_items"]:
        raise UnknownItemError(f"Choose 1 to {config()['max_items']} items.")
    asked = [*numbers, *(seller or {}), *(market or {})]
    if unknown := [n for n in asked if registry.catalog.get(n) is None]:
        raise UnknownItemError(f"Not in the catalog: {', '.join(dict.fromkeys(unknown))}.")

    def facts(number: str) -> SellerInfo:
        info = (seller or {}).get(number) or SellerInfo()
        return info.with_mock_gtin(number) if mock_barcodes else info

    return [
        Item(
            product=registry.catalog.get(n),
            contents=registry.contents(n),
            seller=facts(n),
            market=(market or {}).get(n),
        )
        for n in numbers
    ]
