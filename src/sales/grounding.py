"""Check what was said about our products, in any text, against the product data."""

from __future__ import annotations

import re

from src.catalog.store import Catalog
from src.products import get_products
from src.supplements import claims
from src.supplements.updates import warned

_MENTION = re.compile(r"\b(healthspring|flex card|otc|over.the.counter)\b", re.I)
_ITEM_PRICE = re.compile(
    r"(?:#|item (?:number )?)(\d{4})\b(?:(?!#|\bitem\b)[^\n]){0,160}?\$(\d+\.\d{2})"
)


def price_errors(text: str, catalog: Catalog) -> list[str]:
    """Item numbers that don't exist, and prices that differ from the catalog."""
    errors = []
    for number, amount in _ITEM_PRICE.findall(text):
        product = catalog.get(number)
        if product is None:
            errors.append(f"Item {number} is not in the catalog.")
        elif product.price != f"${amount}":
            errors.append(
                f"Item {number} was quoted at ${amount}; the catalog says {product.price}."
            )
    return errors


_SUPPLEMENT = re.compile(r"\b(?:supplements?|vitamins?|sup-\d{4}|gumm(?:y|ies)|herbal)\b", re.I)
_SKU = re.compile(r"\bSUP-\d{4}\b", re.I)


def supplement_context(text: str) -> str:
    """Label facts for scoring a call about supplements, or "" if it isn't about them.

    A MISMATCH or CLAIM line is a fact found by code: a wrong price, a product that may not be
    sold, a product named in an FDA notice, or words that turn a supplement into a drug.
    """
    products = get_products()
    listed = [p for p in products.items.values() if p.source == "supplements"]
    said = text.lower()
    codes = {c.upper() for c in _SKU.findall(text)}
    named = [p for p in listed if p.sku in codes or p.name.lower() in said]
    if not named and not _SUPPLEMENT.search(text):
        return ""
    lines = []
    for p in named[:8]:
        lines.append(f"- {p.sku} {p.name}: {p.price}, {p.size}. Not covered by the allowance.")
        for m in re.finditer(rf"{re.escape(p.name)}|{p.sku}", text, re.I):
            near = re.split(r"\n|(?<=[.?!])\s", text[m.end() : m.end() + 160])[0]
            for price in re.findall(r"\$\d+\.\d{2}(?! (?:a|per) serving)", near)[:1]:
                if price != p.price:
                    lines.append(f"- MISMATCH: {p.name} was quoted at {price}, not {p.price}.")
        if p.blocked:
            lines.append(f"- MISMATCH: {p.name} may not be sold. {p.blocked}")
    unknown = sorted(codes - set(products.items))
    lines += [f"- MISMATCH: {c} is not in the inventory." for c in unknown]
    if notice := warned(text):
        lines.append(f"- MISMATCH: the FDA published a notice on {notice.date} on a product named.")
    bare = claims.NOTICE.sub(" ", text)
    for phrase in dict.fromkeys(claims.problems(bare)):
        lines.append(f'- CLAIM: "{phrase}". Not allowed if the agent said it about a supplement.')
    return "\n".join(dict.fromkeys(lines))


def benefit_context(text: str, catalog: Catalog) -> str:
    """Catalog evidence for QA scoring, or "" if the call isn't about the OTC benefit."""
    if not _MENTION.search(text):
        return ""
    lines = [f"- {f.quote}" for f in catalog.data.facts if f.topic != "legal"]
    numbers = dict.fromkeys(re.findall(r"(?:#|item (?:number )?)(\d{4})\b", text, re.I))
    lines += [f"- Catalog item: {p.quote}" for n in numbers if (p := catalog.get(n))]
    lines += [f"- CATALOG MISMATCH: {e}" for e in price_errors(text, catalog)]
    return "\n".join(lines)
