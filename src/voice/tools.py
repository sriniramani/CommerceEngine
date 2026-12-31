"""The seven tools. Each has a strict input schema, and each checks the rules itself.

The gates are here, not in the conversation: a tool refuses an order that was not read back and
confirmed, and refuses account work without a fresh identity check, whoever calls it.
All results are simulated. Nothing is charged or shipped.
"""

from __future__ import annotations

import hmac
import json
import time
from collections.abc import Callable
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from src import basket
from src.catalog.models import format_cents
from src.voice.compliance import DISCLAIMER
from src.voice.shop import MAX_QUANTITY, Item, Member, Shop

Reason = Literal[
    "unopened", "opened", "damaged", "wrong_item", "missing", "quality", "changed_mind"
]
Sku = Field(pattern=r"^(?:SUP-)?\d{4}$")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Line(Strict):
    sku: str = Sku
    quantity: int = Field(ge=1, le=MAX_QUANTITY)


class VerifyUserIdentity(Strict):
    """Check a member's ID and PIN. Needed before any account detail, order or return."""

    user_id: str = Field(pattern=r"^usr_\d{4}$")
    auth_token: str = Field(pattern=r"^\d{4}$", description="The member's 4-digit PIN")


class SearchInventory(Strict):
    """Find products by need or name. Returns SKU, name, price, stock and approved claims."""

    query: str = Field(min_length=1, max_length=200)
    category: Literal["any", "supplement", "otc"] = "any"
    max_price_cents: int | None = Field(default=None, gt=0)


class GetProductLabel(Strict):
    """The printed facts for one product, word for word."""

    sku: str = Sku


class CalculateCartAndPromos(Strict):
    """Exact totals. A code that is unknown, expired or not allowed gives no discount."""

    cart_items: list[Line] = Field(min_length=1, max_length=20)
    promo_code: str = Field(default="", max_length=20)
    user_tier: Literal["guest", "standard", "plus"] = "guest"


class CreateOrder(Strict):
    """Place the exact order that was read back and confirmed."""

    user_id: str = Field(pattern=r"^usr_\d{4}$")
    cart_items: list[Line] = Field(min_length=1, max_length=20)
    payment_ref: str
    shipping_id: str


class InitiateReturnOrRefund(Strict):
    """Start a return for an item in one of the member's own orders."""

    order_id: str = Field(pattern=r"^ORD-\d{5}$")
    sku: str = Sku
    reason: Reason


class EscalateToHuman(Strict):
    """Hand the call to a person with a short summary that has no personal details."""

    reason: str = Field(max_length=100)
    transcript_summary: str = Field(max_length=600)
    urgency_level: Literal["normal", "high", "emergency"]


TOOLS: dict[str, type[Strict]] = {
    "verify_user_identity": VerifyUserIdentity,
    "search_inventory": SearchInventory,
    "get_product_label": GetProductLabel,
    "calculate_cart_and_promos": CalculateCartAndPromos,
    "create_order": CreateOrder,
    "initiate_return_or_refund": InitiateReturnOrRefund,
    "escalate_to_human": EscalateToHuman,
}


def schemas() -> list[dict[str, Any]]:
    """Tool definitions in the JSON Schema form that model APIs accept."""
    return [
        {
            "type": "function",
            "name": name,
            "description": (model.__doc__ or "").strip(),
            "parameters": model.model_json_schema(),
        }
        for name, model in TOOLS.items()
    ]


def quote_key(lines: list[Line]) -> str:
    return json.dumps(sorted((x.sku, x.quantity) for x in lines))


class Toolbox:
    """The tools for one call. It holds the identity check and the confirmed total."""

    def __init__(self, shop: Shop, clock: Callable[[], float] = time.monotonic) -> None:
        self.shop, self.clock = shop, clock
        self.member: Member | None = None
        self.verified_at = 0.0
        self.failures = 0
        self.locked = False
        self.used: list[str] = []  # this turn's tools, for the audit log
        self.amounts: set[str] = set()  # every price a tool has returned
        self.seen: set[str] = set()  # product names a tool has returned
        self.quoted: dict[str, Any] | None = None
        self.confirmed = ""

    def call(self, name: str, **given: Any) -> dict[str, Any]:
        """Run a tool. Bad input or a broken rule gives ``error``, never an exception."""
        self.used.append(name)
        try:
            data = TOOLS[name].model_validate(given)
        except ValidationError as e:
            return {"error": "bad_input", "fields": [str(x["loc"][0]) for x in e.errors()]}
        return getattr(self, f"_{name}")(data)

    # -- identity --

    def signed_in(self) -> Member | None:
        """The member, or None once the check is too old."""
        if (
            self.member
            and self.clock() - self.verified_at > self.shop.rules["identity"]["minutes"] * 60
        ):
            self.member, self.confirmed = None, ""
        return self.member

    def _verify_user_identity(self, d: VerifyUserIdentity) -> dict[str, Any]:
        if self.locked:
            return {"error": "locked"}
        member = self.shop.members.get(d.user_id)
        # The same answer for an unknown ID and a wrong PIN, so IDs can't be guessed.
        if not hmac.compare_digest(member.pin if member else "none", d.auth_token) or not member:
            self.member, self.failures = None, self.failures + 1
            self.locked = self.failures >= self.shop.rules["identity"]["tries"]
            return {"error": "locked" if self.locked else "no_match"}
        self.member, self.verified_at, self.failures = member, self.clock(), 0
        return {"verified": True, "tier": member.tier}

    # -- products --

    def _show(self, item: Item) -> dict[str, Any]:
        self.amounts.add(item.price)
        self.seen.add(item.name)
        return {
            "sku": item.sku, "name": item.name, "price": item.price, "in_stock": item.in_stock,
            "kind": item.kind, "claims": list(item.claims),
        }  # fmt: skip

    def _search_inventory(self, d: SearchInventory) -> dict[str, Any]:
        def fits(i: Item) -> bool:
            cheap = d.max_price_cents is None or i.price_cents <= d.max_price_cents
            return cheap and d.category in ("any", i.kind)

        rows = [(s, i) for s, i in self.shop.named(d.query, limit=8) if fits(i)]
        best = rows[0][0] if rows else 0.0
        # One shared word, such as "sleep", is a need and not a product name.
        by_name = best >= 0.62 and self.shop.shared(d.query, rows[0][1]) >= 2
        if by_name or best == 1.0:
            found = [i for s, i in rows if s >= best * 0.85]
        else:
            found = [i for i in self.shop.for_need(d.query, d.max_price_cents) if fits(i)]
        return {
            "matched_by": "name" if by_name or best == 1.0 else "need",
            "items": [self._show(i) for i in found[:3]],
        }

    def _get_product_label(self, d: GetProductLabel) -> dict[str, Any]:
        item = self.shop.items.get(d.sku)
        if item is None:
            return {"error": "unknown_sku"}
        return {
            **self._show(item),
            "ingredients": list(item.ingredients), "directions": item.directions,
            "warnings": item.warnings, "marks": list(item.marks), "source": item.source,
            "disclaimer": DISCLAIMER if item.kind == "supplement" else "",
        }  # fmt: skip

    # -- money --

    def _calculate_cart_and_promos(self, d: CalculateCartAndPromos) -> dict[str, Any]:
        lines = []
        for x in d.cart_items:
            item = self.shop.items.get(x.sku)
            if item is None:
                return {"error": "unknown_sku", "sku": x.sku}
            if item.blocked:
                return {"error": "not_sold", "sku": x.sku}
            if not item.in_stock:
                return {"error": "out_of_stock", "sku": x.sku}
            lines.append((item, x.quantity))
        subtotal = sum(i.price_cents * q for i, q in lines)
        cut, free, problem = 0, False, ""
        if code := d.promo_code.upper():
            promo = self.shop.promos.get(code)
            if promo is None:
                problem = "unknown"
            elif promo.ends < self.shop.today:
                problem = "expired"
            elif promo.tier and promo.tier != d.user_tier:
                problem = "members_only"
            elif subtotal < promo.min_cents:
                problem = "below_minimum"
            else:
                base = sum(i.price_cents * q for i, q in lines if promo.kind in ("", i.kind))
                if promo.kind and not base:
                    problem = "wrong_items"
                cut = min(promo.cents, subtotal) if promo.cents else base * promo.percent // 100
                free = promo.free_shipping
        ship = self.shop.rules["shipping"]
        after = subtotal - cut
        shipping = 0 if free or after >= ship["free_from_cents"] else ship["fee_cents"]
        quote = {
            "lines": [
                {**self._show(i), "quantity": q, "line_total": format_cents(i.price_cents * q)}
                for i, q in lines
            ],
            "subtotal": format_cents(subtotal), "discount": format_cents(cut),
            "shipping": format_cents(shipping), "total": format_cents(after + shipping),
            "promo_code": "" if problem else d.promo_code.upper(), "promo_problem": problem,
            "tax": "Sales tax is added at checkout where it applies.",
        }  # fmt: skip
        money = ("subtotal", "discount", "shipping", "total")
        self.amounts |= {str(quote[k]) for k in money} | {
            str(x["line_total"]) for x in quote["lines"]
        }  # type: ignore[index]
        self.quoted, self.confirmed = {"key": quote_key(d.cart_items), **quote}, ""
        return quote

    def offers(self, tier: str) -> list[tuple[str, str]]:
        """Codes this caller can really use today."""
        found = [
            (k, p.about)
            for k, p in self.shop.promos.items()
            if p.ends >= self.shop.today and p.tier in ("", tier)
        ]
        self.amounts |= {w.rstrip(",.") for _, about in found for w in about.split() if "$" in w}
        return found

    def confirm(self) -> None:
        """The caller said yes to the total that was read back."""
        self.confirmed = self.quoted["key"] if self.quoted else ""

    def _create_order(self, d: CreateOrder) -> dict[str, Any]:
        member = self.signed_in()
        if member is None or member.user_id != d.user_id:
            return {"error": "not_verified"}
        if not self.quoted or self.confirmed != quote_key(d.cart_items):
            return {"error": "not_confirmed"}
        if any(p.level == "stop" for p in basket.check([x.sku for x in d.cart_items]).problems):
            return {"error": "unsafe_together"}
        if d.payment_ref != member.payment_ref or d.shipping_id != member.shipping_id:
            return {"error": "not_on_file"}
        total, self.quoted, self.confirmed = self.quoted["total"], None, ""
        return {
            "order_id": f"ORD-{member.user_id[-4:]}{len(member.orders) + 1}",
            "status": "created_simulated", "total": total,
            "delivery": self.shop.rules["shipping"]["days"],
        }  # fmt: skip

    # -- after the sale --

    def _initiate_return_or_refund(self, d: InitiateReturnOrRefund) -> dict[str, Any]:
        member = self.signed_in()
        if member is None:
            return {"error": "not_verified"}
        order = next((o for o in member.orders if o.order_id == d.order_id), None)
        if order is None or d.sku not in order.skus:
            return {"error": "not_found"}
        days = (self.shop.today - order.delivered).days
        limit = self.shop.rules["returns"]["days"]
        if days > limit:
            return {"error": "too_late", "days": days, "limit": limit}
        if d.reason in ("opened", "changed_mind"):
            return {"error": "opened", "limit": limit}
        item = self.shop.items[d.sku]
        refund = format_cents(item.price_cents * order.skus[d.sku])
        self.amounts.add(refund)
        self.seen.add(item.name)
        return {
            "status": "return_started_simulated", "return_id": f"RET-{d.order_id[4:]}",
            "refund": refund, "send_back": d.reason in ("unopened", "wrong_item"),
        }  # fmt: skip

    def _escalate_to_human(self, d: EscalateToHuman) -> dict[str, Any]:
        return {"status": "handed_over_simulated", "urgency": d.urgency_level}
