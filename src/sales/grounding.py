"""Check item numbers and prices in any text against the catalog."""

from __future__ import annotations

import re

from src.catalog.store import Catalog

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


def benefit_context(text: str, catalog: Catalog) -> str:
    """Catalog evidence for QA scoring, or "" if the call isn't about the OTC benefit."""
    if not _MENTION.search(text):
        return ""
    lines = [f"- {f.quote}" for f in catalog.data.facts if f.topic != "legal"]
    numbers = dict.fromkeys(re.findall(r"(?:#|item (?:number )?)(\d{4})\b", text, re.I))
    lines += [f"- Catalog item: {p.quote}" for n in numbers if (p := catalog.get(n))]
    lines += [f"- CATALOG MISMATCH: {e}" for e in price_errors(text, catalog)]
    return "\n".join(lines)
