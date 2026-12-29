"""Made-up seller and market facts for a demo with no commercial use.

Each value depends only on the item number and the catalog price, so a demo looks the same every
time. Facts the seller gave are kept. Everything filled in here is marked mock or simulated, and an
item with mock facts can never be marked ready or sent. Competitors have no real company's name.
"""

from __future__ import annotations

import hashlib
from datetime import date

from src.catalog.models import Product
from src.publisher.items import Competitor, MarketIntel, SellerInfo, mock_gtin

SOURCE = "Simulated for this demo"


def _between(product: Product, name: str, low: float, high: float) -> float:
    """A steady number in a range, chosen by the item and the name of the value."""
    seed = hashlib.sha256(f"{product.item_number}:{name}".encode()).digest()
    return low + (high - low) * int.from_bytes(seed[:4], "big") / 0xFFFFFFFF


def _shelf_price(cents: float) -> int:
    """A price that ends in 9, such as $8.49."""
    return max(99, round(cents / 10) * 10 - 1)


def seller(product: Product, given: SellerInfo) -> SellerInfo:
    price = given.price_cents or _shelf_price(
        product.price_cents * _between(product, "price", 1.2, 1.45)
    )
    number = product.item_number
    assumed = {
        "price_cents": price,
        "cost_cents": max(1, round(price * _between(product, "cost", 0.3, 0.42))),
        "fee_cents": round(price * _between(product, "fee", 0.15, 0.2)),
        "conversion_rate": round(_between(product, "orders", 0.08, 0.15), 2),
        "gtin": mock_gtin(number),
        "brand": "Example Brand",
        "product_type": "DEMO_PRODUCT",
        "page_url": f"https://example.com/items/{number}.html",
        "image_url": f"https://example.com/images/{number}.jpg",
        "availability": "in_stock",
    }
    missing = {k: v for k, v in assumed.items() if getattr(given, k) is None}
    return given.model_copy(update={**missing, "may_sell": True, "mock": True})


def market(product: Product, price_cents: int) -> MarketIntel:
    rivals = [
        Competitor(
            name=f"Competitor {letter}",
            price_cents=_shelf_price(price_cents * _between(product, letter, 0.88, 1.22)),
            review_score=round(_between(product, f"{letter} stars", 3.8, 4.8), 1),
        )
        for letter in "ABC"
    ]
    prices = [r.price_cents for r in rivals]
    word = product.name.split(" (")[0].split(",")[0].lower()
    return MarketIntel(
        source=SOURCE,
        as_of=date.today(),
        simulated=True,
        competitors=rivals,
        buy_box_cents=min(prices),
        lowest_fba_cents=sorted(prices)[1],
        category_average_cents=round(sum(prices) / len(prices)),
        best_seller_rank=round(_between(product, "rank", 200, 9000)),
        review_score=round(sum(r.review_score or 0 for r in rivals) / len(rivals), 1),
        top_keywords=[f"{word} {product.packaging}".strip(), f"buy {word} online"],
        buyer_complaints=["The count on the box is hard to find", "The print is too small"],
    )
