"""The cart on the server: prices, the safety check, the FSA split and a simulated order.

The browser sends product numbers and quantities only. Every price comes from here.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from typing import Any

from pydantic import BaseModel, Field

from src import basket
from src.products import get_products
from src.voice.shop import MAX_QUANTITY, get_shop
from src.voice.tools import Toolbox
from storefront import fsa

# General label advice. It is shown, but it isn't a reason to hold a product back.
_ADVICE = re.compile(r"^Never take more than 4 g", re.I)


class CartError(ValueError):
    """The cart can't be used as it is. The text is for the shopper."""


class Review(BaseModel):
    verdict: str
    problems: list[basket.Problem] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    totals: list[dict[str, Any]] = Field(default_factory=list)
    uncounted: list[str] = Field(default_factory=list)
    note: str = basket.NOTE


def review(skus: list[str], about_me: str = "") -> Review:
    """``stop``, ``ask`` or ``ok`` for these products together and for this person."""
    if not skus:
        return Review(verdict="ok")
    try:
        found = basket.check(skus, about_me)
    except KeyError as e:
        raise CartError(f"We don't sell item {e.args[0]}.") from e
    problems = [p for p in found.problems if not _ADVICE.match(p.text)]
    levels = {p.level for p in problems}
    return Review(
        verdict="stop" if "stop" in levels else "ask" if levels else "ok",
        problems=problems,
        notes=[p.text for p in found.problems if _ADVICE.match(p.text)],
        totals=[
            {"nutrient": t.nutrient, "amount": basket.in_units(t.mg),
             "limit": basket.in_units(t.limit_mg), "percent": round(100 * t.mg / t.limit_mg)}
            for t in found.totals
        ],
        uncounted=found.uncounted,
    )  # fmt: skip


def quote(items: dict[str, int], promo: str = "") -> dict[str, Any]:
    """Exact totals, and how much of the goods an FSA usually covers."""
    products = get_products()
    bad = [q for q in items.values() if not 1 <= q <= MAX_QUANTITY]
    if bad:
        raise CartError(f"Choose between 1 and {MAX_QUANTITY} of each item.")
    for sku in items:
        p = products.get(sku)
        if p is None:
            raise CartError(f"We don't sell item {sku}.")
        if p.blocked or p.for_children or not p.in_stock:
            raise CartError(f"{p.name} isn't available now. Please remove it.")
    split = {"eligible": 0, "letter": 0, "ask": 0}
    for sku, n in items.items():
        p = products.items[sku]
        split[fsa.rule(p).status] += p.price_cents * n
    empty = {"lines": [], "subtotal": "$0.00", "discount": "$0.00", "shipping": "$0.00",
             "total": "$0.00", "promo_code": "", "promo_problem": "", "tax": ""}  # fmt: skip
    if items:
        lines = [{"sku": s, "quantity": n} for s, n in items.items()]
        given = Toolbox(get_shop()).call(
            "calculate_cart_and_promos", cart_items=lines, promo_code=promo
        )
        if "error" in given:
            raise CartError("The cart couldn't be priced. Please check each item.")
        empty = given
    goods = sum(split.values())
    free_from = get_shop().rules["shipping"]["free_from_cents"]
    return {
        **empty, "fsa": split, "goods_cents": goods, "free_from_cents": free_from,
        "to_free_cents": max(0, free_from - goods) if items else 0,
    }  # fmt: skip


def key(items: dict[str, int], about_me: str, promo: str) -> str:
    """Ties an order to exactly what the shopper was shown."""
    text = json.dumps([sorted(items.items()), about_me, promo])
    return hashlib.sha256(text.encode()).hexdigest()[:24]


def order(
    items: dict[str, int], about_me: str, promo: str, seen: str, asked: bool
) -> dict[str, Any]:
    """Place a simulated order. Nothing is charged, shipped or stored."""
    if not items:
        raise CartError("Your cart is empty.")
    if seen != key(items, about_me, promo):
        raise CartError("Your cart changed. Please look at it again.")
    checked = review(list(items), about_me)
    if checked.verdict == "stop":
        raise CartError("These items aren't safe together. Please remove one first.")
    if checked.verdict == "ask" and not asked:
        raise CartError("Please ask a pharmacist or doctor about the notes first.")
    priced = quote(items, promo)
    return {
        "order_id": f"DEMO-{uuid.uuid4().hex[:8].upper()}", "status": "simulated",
        "total": priced["total"], "delivery": get_shop().rules["shipping"]["days"],
    }  # fmt: skip
