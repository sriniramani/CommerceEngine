"""Text and markup that code adds to a draft, so no model can change a price, dose or warning."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

from shared import pages
from shared.schemas import Evidence, FeedItem


def table(item: FeedItem) -> str:
    rows = "\n".join(f"| {i.name} | {i.amount} |" for i in item.ingredients)
    return f"| Ingredient | Amount per serving |\n|---|---|\n{rows}"


def warnings(item: FeedItem) -> str:
    return "\n".join(f"- {w}" for w in item.warnings) or "- Read the label before use."


def cite(text: str, evidence: list[Evidence]) -> str:
    """Turn [E1] into a link to the source."""
    links = {e.id: f"[({e.source}{f', {e.year}' if e.year else ''})]({e.url})" for e in evidence}
    return re.sub(r"\[(E\d+)\]", lambda m: links.get(m[1], m[0]), text)


def sources(text: str, evidence: list[Evidence]) -> str:
    """The sources a text cites, as a list."""
    used = {e.url: e for e in evidence if f"[{e.id}]" in text}.values()
    return "\n".join(f"- [{e.title}]({e.url}). {e.source}{f', {e.year}' if e.year else ''}."
                     for e in used)  # fmt: skip


def product_schema(item: FeedItem, brand: str, description: str) -> dict[str, Any]:
    stock = {"in_stock": "InStock", "out_of_stock": "OutOfStock", "pre_order": "PreOrder",
             "backorder": "BackOrder"}  # fmt: skip
    offer: dict[str, Any] = {
        "@type": "Offer", "url": item.url, "price": f"{item.price:.2f}", "priceCurrency": "USD",
    }  # fmt: skip
    if item.availability in stock:
        offer["availability"] = f"https://schema.org/{stock[item.availability]}"
    node: dict[str, Any] = {
        "@type": "Product",
        "name": item.name,
        "sku": item.sku,
        "brand": {"@type": "Brand", "name": brand},
        "description": description or item.current_description or item.name,
        "category": item.category,
        "url": item.url,
        "offers": offer,
        "additionalProperty": [
            {"@type": "PropertyValue", "name": i.name, "value": f"{i.amount} per serving"}
            for i in item.ingredients
        ],
    }
    if item.gtin:
        node["gtin"] = item.gtin
    if item.image_url:
        node["image"] = item.image_url
    if item.rating and item.review_count:  # real customer ratings only, from the feed
        node["aggregateRating"] = {
            "@type": "AggregateRating",
            "ratingValue": item.rating,
            "reviewCount": item.review_count,
        }
    return node


def faq_schema(markdown: str) -> dict[str, Any] | None:
    """FAQPage markup from the questions that are really on the page."""
    found = pages.read(pages.to_html(markdown), "https://page.example/").questions
    if not found:
        return None
    return {
        "@type": "FAQPage",
        "mainEntity": [
            {"@type": "Question", "name": q.question,
             "acceptedAnswer": {"@type": "Answer", "text": q.answer}}
            for q in found
        ],
    }  # fmt: skip


def graph(*nodes: dict[str, Any] | None) -> dict[str, Any]:
    return {"@context": "https://schema.org", "@graph": [n for n in nodes if n]}


def site(item: FeedItem) -> str:
    parts = urlsplit(item.url)
    return f"{parts.scheme}://{parts.netloc}"
