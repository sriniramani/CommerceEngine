"""What the voice agent can sell, and the simulated members, orders, codes and rules around it.

Products are real: the HealthSpring catalog (628 items) and the supplement inventory (1,000).
Members, PINs and orders are simulated in members.json. Codes, fees and rules are in sandbox.yaml.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from datetime import date, timedelta
from functools import cached_property, lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict

from src.catalog.models import format_cents
from src.catalog.store import get_catalog
from src.products import get_products
from src.supplements import finder
from src.supplements.models import get_guide

SANDBOX = Path(__file__).resolve().parents[2] / "data" / "voice" / "sandbox.yaml"
MAX_QUANTITY = 20
_SKIP = set(
    "a an and the of for with in to my me i it is on at by or some any one two three please item "
    "product bottle bottles pack box count buy order get want need do you have your that this "
    "would like".split()
)
# Catalog sections that hold things a person swallows, so the safety question applies.
_NOT_TAKEN = re.compile(
    r"bathroom|dental|denture|first aid|foot|supports|braces|incontinence|diabetes care|"
    r"diagnostic|monitor|home|skin|sun|wart|ear|eye|insect|thermometer|personal|device|lip",
    re.I,
)


class Item(BaseModel):
    model_config = ConfigDict(frozen=True)

    sku: str
    name: str
    price_cents: int
    kind: Literal["supplement", "otc"]
    category: str
    in_stock: bool
    blocked: str = ""  # why it may not be sold
    taken: bool  # swallowed, so ask the safety question before an order
    claims: tuple[str, ...] = ()
    ingredients: tuple[str, ...] = ()
    directions: str = ""
    warnings: str = ""
    marks: tuple[str, ...] = ()
    source: str = ""

    @property
    def price(self) -> str:
        return format_cents(self.price_cents)


class Promo(BaseModel):
    about: str
    ends: date
    percent: int = 0
    cents: int = 0
    min_cents: int = 0
    kind: str = ""
    tier: str = ""
    free_shipping: bool = False


class Order(BaseModel):
    order_id: str
    skus: dict[str, int]
    delivered: date


class Member(BaseModel):
    user_id: str
    pin: str
    tier: Literal["standard", "plus"]
    payment_ref: str
    shipping_id: str
    orders: list[Order]


def words(text: str) -> list[str]:
    text = re.sub(r"['’]", "", text.lower())
    found = re.findall(r"[a-z]+\d*|\d+(?:\.\d+)?", text)
    return [w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w
            for w in found if w not in _SKIP]  # fmt: skip


def plain(text: str) -> str:
    text = re.sub(r"['’]", "", text.lower())
    return " ".join(re.findall(r"[a-z0-9.%]+", text)).replace(". ", " ").strip(".")


class Shop:
    def __init__(self) -> None:
        self.rules: dict[str, Any] = yaml.safe_load(SANDBOX.read_text(encoding="utf-8"))
        self.today: date = self.rules["today"]
        self.promos = {k: Promo(**v) for k, v in self.rules["promos"].items()}
        # A blocked product stays known, so a caller hears why, but it is never offered or sold.
        self.items: dict[str, Item] = {
            p.sku: Item(
                sku=p.sku, name=p.name, price_cents=p.price_cents,
                kind="supplement" if p.source == "supplements" else "otc", category=p.category,
                in_stock=p.in_stock and not p.blocked, blocked=p.blocked,
                taken=p.source == "supplements" or not _NOT_TAKEN.search(p.category),
                claims=p.claims, ingredients=p.contains if p.source == "supplements" else (),
                directions=p.directions, marks=p.marks,
                warnings=f"{p.warnings} {p.california}".strip(),
                source=p.label_url or "HealthSpring 2026 OTC catalog",
            )
            for p in get_products().items.values()
            if p.source == "catalog" or not p.for_children
        }  # fmt: skip

    def update(self, sku: str, **changes: Any) -> None:
        """Change an item in this copy of the shop. The simulation uses it for its own copy."""
        self.items[sku] = self.items[sku].model_copy(update=changes)
        self.__dict__.pop("_plain_names", None)

    @cached_property
    def _index(self) -> tuple[dict[str, set[str]], dict[str, float]]:
        names = {k: set(words(i.name)) for k, i in self.items.items()}
        seen = Counter(w for ws in names.values() for w in ws)
        return names, {w: math.log(1 + len(names) / n) for w, n in seen.items()}

    def named(self, text: str, limit: int = 3) -> list[tuple[float, Item]]:
        """Items whose name fits what was said. The score is 1.0 when every word matches."""
        said = set(words(text))
        for sku in re.findall(r"\bsup[- ]?(\d{4})\b", text.lower()):
            if item := self.items.get(f"SUP-{sku}"):
                return [(1.0, item)]
        for number in re.findall(r"\bitem (?:number )?(\d{4})\b", text.lower()):
            if item := self.items.get(number):
                return [(1.0, item)]
        if whole := self.whole_name(text):
            return [(1.0, whole)]
        names, weight = self._index
        known = said & weight.keys()
        if not known:
            return []
        total = sum(weight[w] for w in known)
        rows = []
        for sku, ws in names.items():
            if hit := ws & known:
                shared = sum(weight[w] for w in hit)
                of_name = shared / sum(weight[w] for w in ws)
                rows.append((2 * (shared / total) * of_name / (shared / total + of_name), sku))
        rows.sort(key=lambda r: (-r[0], self.items[r[1]].price_cents, r[1]))
        return [(score, self.items[sku]) for score, sku in rows[:limit]]

    @cached_property
    def _plain_names(self) -> list[tuple[str, Item]]:
        """Names without punctuation, longest first. Where two items share one, stock wins."""
        rows = sorted(
            ((plain(i.name), i) for i in self.items.values()),
            key=lambda r: (-len(r[0]), not r[1].in_stock, r[1].price_cents),
        )
        return [r for r in rows if len(r[0]) > 5]

    def whole_name(self, text: str) -> Item | None:
        """The item whose full name was said, word for word."""
        heard = f" {plain(text)} "
        return next((i for name, i in self._plain_names if f" {name} " in heard), None)

    def shared(self, text: str, item: Item) -> int:
        """How many words of the item's name were said."""
        return len(set(words(text)) & self._index[0][item.sku])

    def for_need(self, text: str, max_cents: int | None = None, limit: int = 3) -> list[Item]:
        """Items for a need such as "sleep". Supplements must pass the finder's checks."""
        guide = get_guide()
        lowered = text.lower()
        purposes = finder.purposes_by_words(lowered, guide)[:1]
        keys = finder.named_ingredients(lowered, guide) or [
            k
            for k, e in guide.ingredients.items()
            if any(u.purpose in purposes and u.evidence in ("nutrient", "some") for u in e.uses)
        ]
        # No health details are known here, so leave out ingredients known to interact widely.
        keys = [k for k in keys if "any_medicine" not in guide.ingredients[k].caution]
        picked = finder.pick(keys, finder.Person(), max_cents, limit)
        found = [self.items[p.sku] for p in picked]
        if len(found) < limit:
            for q in get_catalog().search(text, limit=20):
                item = self.items[q.item_number]
                if item.blocked:
                    continue
                if len(found) < limit and (max_cents is None or item.price_cents <= max_cents):
                    found.append(item)
        return found

    @cached_property
    def members(self) -> dict[str, Member]:
        """The same simulated members every time."""
        rows = json.loads(SANDBOX.with_name("members.json").read_text(encoding="utf-8"))["members"]
        return {
            r["user_id"]: Member(
                user_id=r["user_id"], pin=r["pin"], tier=r["tier"],
                payment_ref=f"pay_sim_{n:04d}", shipping_id=f"ship_sim_{n:04d}",
                orders=[
                    Order(
                        order_id=o["order_id"], skus=o["skus"],
                        delivered=self.today - timedelta(days=o["days_ago"]),
                    )
                    for o in r["orders"]
                ],
            )
            for n, r in enumerate(rows, 1)
        }  # fmt: skip


@lru_cache(maxsize=1)
def get_shop() -> Shop:
    return Shop()
