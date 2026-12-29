"""The critic. It reads the finished files and compares them with the source data."""

from __future__ import annotations

import html
import json
import re
from collections.abc import Iterator
from typing import Any

from src.catalog.store import Catalog
from src.publisher.items import Item, config, dollars
from src.studio.auditor import load_rules
from src.studio.renderer import MATERIAL_ID_PENDING, disclaimers

_MONEY = re.compile(r"\$\d[\d,]*(?:\.\d{2})?")
_SCRIPT = re.compile(r'<script type="application/ld\+json">([\s\S]*?)</script>')
_BANNED_KEYS = {"aggregateRating", "review", "reviewCount", "ratingValue"}
# Fields that hold our own words, as opposed to rules that name words to avoid.
_COPY_KEYS = {"title", "description", "bullets", "summary", "say", "keywords", "heading", "body",
              "questions", "item_name", "bullet_point", "product_description", "disclosure",
              "meta"}  # fmt: skip


def _visible(page: str) -> str:
    page = re.sub(r"<(style|script|svg|title)[\s\S]*?</\1>|<[^>]+>", " ", page)
    return _flat(html.unescape(page))


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)


def _copy(value: Any) -> Iterator[str]:
    if isinstance(value, dict):
        for k, v in value.items():
            yield from _strings(v) if k in _COPY_KEYS else _copy(v)
    elif isinstance(value, list):
        for v in value:
            yield from _copy(v)


def _keys(value: Any) -> Iterator[str]:
    if isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from _keys(v)
    elif isinstance(value, list):
        for v in value:
            yield from _keys(v)


def _wording(where: str, texts: Iterator[str], item: Item, catalog: Catalog) -> list[str]:
    """Banned words in our own copy. Product names and fixed legal text are left out."""
    p = item.product
    fixed = [*item.warnings, *(f.quote for f in catalog.data.facts), p.label, p.name]
    names = sorted({*fixed, *(re.sub(r"[^\w\s-]", " ", p.name).lower().split("  "))},
                   key=len, reverse=True)  # fmt: skip
    out = []
    for text in texts:
        for known in filter(None, names):
            text = re.sub(re.escape(known), " ", text, flags=re.I)
        for rule in load_rules()["prohibited"]:
            if found := re.search(rule["pattern"], text, re.I):
                out.append(f'{where}: "{found[0]}". {rule["reason"]}')
    return out


def _nodes(page: str) -> list[dict[str, Any]]:
    """The structured data in a page. Empty if it is absent or broken."""
    script = _SCRIPT.search(page)
    try:
        return json.loads(script[1])["@graph"] if script else []
    except (KeyError, TypeError, ValueError):
        return []


def _page(item: Item, page: str, catalog: Catalog) -> list[str]:
    p, seen, where = item.product, _visible(page), f"Page {item.number}"
    required = [
        p.name, p.price, f"Item {p.item_number}", item.contents.text.rstrip("."),
        *item.warnings, *disclaimers(catalog), MATERIAL_ID_PENDING,
    ]  # fmt: skip
    if p.dual_purpose:
        required.append(catalog.fact("fact:dual_purpose").quote)
    if p.part_b_d:
        required.append(catalog.fact("fact:part_b_d").quote)
    out = [f'{where} must show "{t[:60]}".' for t in required if _flat(t) not in seen]
    if not item.warnings and "WARNING:" in seen:
        out.append(f"{where} has a warning it doesn't need.")
    if wrong := {m for m in _MONEY.findall(html.unescape(page)) if m != p.price}:
        out.append(f"{where} shows a price that isn't the catalog's: {', '.join(sorted(wrong))}.")
    try:
        nodes = {n["@type"]: n for n in _nodes(page)}
        product, questions = nodes["Product"], nodes["FAQPage"]["mainEntity"]
        offer = product["offers"]
        told = [product["name"], product["description"], *(q["name"] for q in questions)]
        told += [q["acceptedAnswer"]["text"] for q in questions]
        told += [x["value"] for x in product["additionalProperty"]]
        facts = (product["sku"], offer["price"], product.get("gtin"), product.get("mpn"))
        brand = product.get("brand", {}).get("name")
    except (TypeError, KeyError, ValueError):
        return [*out, f"{where} has missing or broken structured data."]
    # Search engines and people must be told the same thing.
    out += [f'{where}: "{t[:60]}" is in the data but not on the page.' for t in told
            if _flat(t) not in seen]  # fmt: skip
    s = item.seller
    codes = (None, None, None) if s.mock else (s.gtin, s.mpn, s.brand)
    if facts != (p.item_number, dollars(p.price_cents), *codes[:2]):
        out.append(f"{where}: number, price or barcode differs from the source.")
    if brand != codes[2]:
        out.append(f"{where}: the brand isn't the one the seller gave.")
    if made_up := _BANNED_KEYS & set(_keys(nodes)):
        out.append(f"{where} has ratings or reviews with no source: {', '.join(made_up)}.")
    return out


def _index(page: str, items: list[Item], catalog: Catalog) -> list[str]:
    seen = _visible(page)
    shown = {t for i in items for t in (i.product.name, i.product.price)}
    out = [f'The index page must show "{t[:60]}".'
           for t in (*shown, *disclaimers(catalog), MATERIAL_ID_PENDING)
           if _flat(t) not in seen]  # fmt: skip
    if set(_MONEY.findall(html.unescape(page))) - shown:
        out.append("The index page shows a price that isn't the catalog's.")
    if [x.get("name") for n in _nodes(page) for x in n["itemListElement"]] != [
        i.product.name for i in items
    ]:
        out.append("The index page's structured data doesn't list the items on it.")
    return out


def _channel(name: str, row: dict[str, Any], item: Item) -> list[str]:
    s, where, draft = item.seller, f"{name}, item {item.number}", row.get("draft") or {}
    out = []
    if row.get("ready") and (not s.may_sell or s.mock or row.get("missing")):
        out.append(f"{where} is marked ready but something is missing.")
    if row.get("mock_values") != s.mock:
        out.append(f"{where} doesn't say whether its values are mock.")
    if name == "amazon":
        listing = draft["listing"]["attributes"]
        text = listing["product_description"][0]["value"]
        limits = config()["amazon"]
        if len(listing["item_name"][0]["value"]) > limits["max_title"]:
            out.append(f"{where}: the title is too long.")
        offer = listing.get("purchasable_offer")
        price = offer and round(100 * offer[0]["our_price"][0]["schedule"][0]["value_with_tax"])
        codes = listing.get("externally_assigned_product_identifier")
        code = codes and codes[0]["value"].lstrip("0")
        if price != s.price_cents or code != (s.gtin and s.gtin.lstrip("0")):
            out.append(f"{where}: price or barcode differs from the seller's.")
        if item.product.price in " ".join(_strings(draft)):
            out.append(f"{where}: the plan's price must not appear on a marketplace.")
        if any(w not in draft["a_plus"]["body"] for w in item.warnings):
            out.append(f"{where}: the A+ page is missing a warning.")
    else:
        text = draft["description"]
        own = item.product.price_cents if name in ("google_merchant", "acp_feed") else s.price_cents
        if draft.get("price") != (f"{dollars(own)} USD" if own else None):
            out.append(f"{where}: the price differs from the source.")
        if draft.get("gtin", draft.get("barcode")) != s.gtin or draft.get("brand") != s.brand:
            out.append(f"{where}: barcode or brand differs from the seller's.")
    out += [f'{where} is missing: "{w[:60]}".' for w in item.warnings if w not in text]
    if name == "acp_feed" and draft.get("is_eligible_checkout") is not False:
        out.append(f"{where}: AI agents must not be able to sell medicine for us.")
    return out


def _ads(row: dict[str, Any], item: Item) -> list[str]:
    if row["mock_values"] != item.seller.mock:
        return [f"Ads, item {item.number} doesn't say whether its values are mock."]
    if row["status"] == "BLOCKED":
        return []
    s, floor, where = item.seller, config()["ads"]["margin_floor_pct"], f"Ads, item {item.number}"
    if None in (s.price_cents, s.cost_cents, s.fee_cents, s.conversion_rate):
        return [f"{where}: a bid was set without the numbers it needs."]
    clicks_per_order = 1 / s.conversion_rate
    left = s.price_cents - s.cost_cents - s.fee_cents
    left -= row["max_cost_per_click_cents"] * clicks_per_order
    if 100 * left < floor * s.price_cents - 1e-6:
        return [f"{where}: this bid breaks the {floor}% profit floor."]
    return []


def review(
    files: dict[str, str], items: list[Item], catalog: Catalog, brand: str = ""
) -> list[str]:
    """Every problem found, in plain words. Empty means the kit may go to a person."""
    out = _index(files.get("index.html", ""), items, catalog)
    for item in items:
        page = files.get(f"items/{item.number}.html", "")
        out += _page(item, page, catalog)
        meta = re.findall(r'<(?:title>|meta name="description" content=")([^<"]*)', page)
        out += _wording(f"Page {item.number}", map(html.unescape, meta), item, catalog)
    wanted = {i.number: i for i in items}
    for name in (*config()["channels"], "answer_engines", "ads", "creators"):
        rows = json.loads(files[f"channels/{name}.json"])["items"]
        if [r["item"] for r in rows] != list(wanted):
            out.append(f"{name} doesn't list the items that were asked for.")
            continue
        for row in rows:
            item = wanted[row["item"]]
            out += _wording(f"{name}, item {item.number}", _copy(row), item, catalog)
            if name in config()["channels"]:
                out += _channel(name, row, item)
            elif name == "ads":
                out += _ads(row, item)
            elif name == "answer_engines" and row["warnings"] != item.warnings:
                out.append(f"answer_engines, item {item.number}: a warning is missing.")
            elif name == "creators":
                expected = config()["creators"]["disclosure"].format(
                    brand=brand or catalog.data.brand
                )
                if row["disclosure"] != expected or row["show"] != item.warnings:
                    out.append(f"creators, item {item.number}: disclosure or warning is missing.")
    graph = json.loads(files["jsonld_graph.json"])["@graph"]
    pages = [n for i in items for n in _nodes(files.get(f"items/{i.number}.html", ""))]
    if [n for n in graph if n["@type"] != "ItemList"] != pages:
        out.append("The combined structured data differs from the pages.")
    if json.loads(files["channels/ucp_profile.json"])["ucp"]["services"]:
        out.append("The shopping-agent profile offers a service we don't run.")
    return list(dict.fromkeys(out))
