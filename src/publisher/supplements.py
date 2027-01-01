"""Draft listings for items in the supplement inventory. It takes SUP- numbers.

These are not HealthSpring catalog items, so they get no benefit page and no plan price. The facts
are real: NIH's label record, the barcode, and the price another store showed on a given day. That
price is a reference and never becomes ours. Every draft waits for a person and for the seller's
own facts. A product that may not be sold is refused before anything is written.
"""

from __future__ import annotations

import json
import re
from typing import Any

from src import tracing
from src.listings import page_copy
from src.products import Listing, get_products
from src.publisher.items import SellerInfo, UnknownItemError, config, dollars
from src.supplements import claims
from src.supplements.finder import NOTICE
from src.supplements.market import get_market
from src.supplements.models import get_inventory

DISCLAIMER = (  # 21 CFR 101.93(c), needed beside every structure/function claim
    "This statement has not been evaluated by the Food and Drug Administration. This product is "
    "not intended to diagnose, treat, cure, or prevent any disease."
)
CHANNELS = {
    "google_merchant": ("may_sell", "price_cents", "availability", "page_url", "image_url"),
    "shopify": ("may_sell", "price_cents"),
    "answer_engines": (),
}


def is_supplement(number: str) -> bool:
    return bool(re.fullmatch(r"SUP-\d{4}", number.strip(), re.I))


def _items(numbers: list[str]) -> list[Listing]:
    products, items = get_products(), []
    if not 1 <= len(numbers) <= config()["max_items"]:
        raise UnknownItemError(f"Choose 1 to {config()['max_items']} items.")
    for number in dict.fromkeys(n.strip().upper() for n in numbers):
        item = products.get(number)
        if item is None or item.source != "supplements":
            raise UnknownItemError(f"Not in the supplement inventory: {number}.")
        if item.blocked:
            raise UnknownItemError(f"{number} may not be published. {item.blocked}")
        items.append(item)
    return items


def _warnings(p: Listing) -> list[str]:
    return [w for w in (p.warnings, p.california) if w]


def _facts(p: Listing) -> dict[str, Any]:
    record = get_inventory().get(p.sku)
    assert record is not None
    return {
        "sku": p.sku,
        "title": p.name,
        "brand": p.brand,
        "gtin": p.barcode,
        "size": p.size,
        "serving_size": record.serving_size,
        "supplement_facts": list(p.contains),
        "other_ingredients": record.other_ingredients,
        "directions": p.directions,
        "warnings": _warnings(p),
        "maker_claims": [{"claim": c, "statement": DISCLAIMER} for c in p.claims],
        "page_benefits": [
            {**b, "statement": DISCLAIMER} for b in (page_copy(p.sku) or {}).get("benefits", [])
        ],
        "label_record": p.label_url,
        "price_seen": {
            "amount": dollars(p.price_cents), "currency": "USD", "store": record.store,
            "date": record.price_date, "note": "Another store's price. It is not our offer.",
        },
        "competitor_prices": [
            {"seller": s.seller, "amount": dollars(s.price_cents), "currency": "USD",
             "size": s.size, "date": get_market().read_on, "read_from": s.read_from, "url": s.url}
            for s in get_market().seen(p.sku)
        ],
    }  # fmt: skip


def _draft(p: Listing, seller: SellerInfo, channel: str) -> dict[str, Any]:
    described = f"{p.name}. {p.size}. Contains {', '.join(p.contains)}."
    page = page_copy(p.sku)  # the product page a person approved, if there is one
    if channel == "answer_engines":
        return {
            "summary": described,
            "questions": [
                {"question": f"What is in {p.name}?", "answer": f"{', '.join(p.contains)}."},
                {"question": "How do I use it?", "answer": p.directions or "Read the package."},
                {"question": "Is it covered by my OTC allowance?",
                 "answer": "No. It is not in the HealthSpring OTC catalog."},
                *(page["questions"] if page else []),
            ],
            "warnings": _warnings(p),
            "notice": NOTICE,
        }  # fmt: skip
    more = [f"{b['claim']} (source: {b['source']})" for b in page["benefits"]] if page else []
    return {
        "title": p.name,
        "description": " ".join([described, *more, *_warnings(p), DISCLAIMER]),
        "brand": p.brand,
        "gtin": p.barcode,
        "price": f"{dollars(seller.price_cents)} USD" if seller.price_cents else None,
        "availability": seller.availability,
        "link": seller.page_url,
        "image_link": seller.image_url,  # the store's photo belongs to the store
    }


def review(files: dict[str, str], items: list[Listing]) -> list[str]:
    """Read the finished files and compare them with the source again."""
    out = []
    facts = {f["sku"]: f for f in json.loads(files["supplements/facts.json"])["items"]}
    for p in items:
        f = facts.get(p.sku, {})
        if f.get("supplement_facts") != list(p.contains) or f.get("gtin") != p.barcode:
            out.append(f"{p.sku}: ingredients or barcode differ from the label.")
        for row in f.get("maker_claims", []) + f.get("page_benefits", []):
            if row["statement"] != DISCLAIMER:
                out.append(f"{p.sku}: a claim stands without the FDA statement.")
            if bad := claims.problems(row["claim"]):
                out.append(f'{p.sku}: "{bad[0]}" is a drug claim.')
    for channel in CHANNELS:
        rows = json.loads(files[f"supplements/{channel}.json"])["items"]
        if [r["item"] for r in rows] != [p.sku for p in items]:
            out.append(f"{channel} doesn't list the items that were asked for.")
        for row, p in zip(rows, items, strict=False):
            text = json.dumps(row["draft"], ensure_ascii=False)
            for w in _warnings(p):
                if json.dumps(w, ensure_ascii=False)[1:-1] not in text:
                    out.append(f"{channel}, {p.sku}: a label warning is missing.")
            seen = [p.price_cents, *(s.price_cents for s in get_market().seen(p.sku))]
            if row["price_source"] != "seller" and any(dollars(c) in text for c in seen):
                out.append(f"{channel}, {p.sku}: another store's price is shown as ours.")
            if row["ready"] and row["missing"]:
                out.append(f"{channel}, {p.sku} is marked ready but something is missing.")
    return out


def draft(numbers: list[str], seller: dict[str, SellerInfo] | None = None) -> dict[str, Any]:
    """Status HELD (waiting for a person) or FAILED, with the files and what is still needed."""
    items = _items(numbers)
    given = {k.upper(): v for k, v in (seller or {}).items()}
    with tracing.span("supplement_channels", "agent", {"items": [p.sku for p in items]}) as step:
        files = {"supplements/facts.json": {"items": [_facts(p) for p in items]}}
        for channel, needs in CHANNELS.items():
            rows = []
            for p in items:
                info = given.get(p.sku) or SellerInfo()
                missing = [config()["needs"][n] for n in needs if getattr(info, n) in (None, False)]
                if info.mock:
                    missing.append("real values in place of the mock ones")
                rows.append(
                    {"item": p.sku, "ready": not missing, "missing": missing,
                     "price_source": "seller" if info.price_cents else "none",
                     "draft": _draft(p, info, channel)}
                )  # fmt: skip
            files[f"supplements/{channel}.json"] = {"status": "DRAFT", "items": rows}
        text = {k: json.dumps(v, indent=2, ensure_ascii=False) + "\n" for k, v in files.items()}
        problems = review(text, items)
        step.output = {"problems": problems}
    return {
        "status": "FAILED" if problems else "HELD",
        "items": [p.sku for p in items],
        "problems": problems,
        "files": text,
    }
