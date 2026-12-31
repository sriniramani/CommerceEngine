"""Module 1: read the inventory feed and keep the ten best sellers."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from shared import db as store
from shared.config import DATA, TOP
from shared.schemas import FeedItem


class FeedError(ValueError):
    """The feed can't be used. The message says which row and field."""


_LISTS = ("ingredients", "certifications", "warnings")


def _cell(field: str, text: str) -> Any:
    """CSV cells: ``Magnesium=200 mg|Zinc=10 mg`` for ingredients, ``a|b`` for other lists."""
    if field not in _LISTS:
        return text
    if text.lstrip().startswith("["):
        return json.loads(text)
    parts = [p.strip() for p in text.split("|") if p.strip()]
    if field != "ingredients":
        return parts
    pairs = [p.partition("=") for p in parts]
    return [{"name": name.strip(), "amount": amount.strip()} for name, _, amount in pairs]


def read(path: Path) -> list[FeedItem]:
    text = path.read_text(encoding="utf-8-sig")
    try:
        if path.suffix.lower() == ".csv":
            rows = [
                {k: _cell(k, v) for k, v in row.items() if k and v}
                for row in csv.DictReader(io.StringIO(text))
            ]
        else:
            data = json.loads(text)
            rows = data["products"] if isinstance(data, dict) else data
    except (ValueError, KeyError) as e:
        raise FeedError(f"{path.name} could not be read: {e}") from e
    items: list[FeedItem] = []
    for n, row in enumerate(rows, 1):
        try:
            items.append(FeedItem.model_validate(row))
        except ValidationError as e:
            first = e.errors()[0]
            where = ".".join(str(x) for x in first["loc"])
            raise FeedError(f"{path.name}, item {n}, {where}: {first['msg']}") from e
    if len({i.sku for i in items}) != len(items):
        raise FeedError(f"{path.name} lists the same SKU twice.")
    if not items:
        raise FeedError(f"{path.name} has no products.")
    return items


def best_sellers(items: list[FeedItem], by: str = "revenue") -> list[FeedItem]:
    """At most ten, best first. Equal sales are ordered by SKU, so a rerun gives the same list."""

    def sales(i: FeedItem) -> float:
        return i.units_sold_90d * (i.price if by == "revenue" else 1)

    return sorted(items, key=lambda i: (-sales(i), i.sku))[:TOP]


def save(db: Session, items: list[FeedItem], by: str = "revenue") -> list[store.Product]:
    """Store every product, flag the ten, and return them. A product that left the feed stays,
    without the flag, because its earlier work refers to it."""
    ranks = {i.sku: n for n, i in enumerate(best_sellers(items, by), 1)}
    known = {p.sku: p for p in db.scalars(select(store.Product))}
    for gone in known.values():
        gone.is_top_10, gone.rank = False, None
    for i in items:
        row = known.get(i.sku) or store.Product(sku=i.sku)
        data = i.model_dump()
        for field in ("name", "category", "dosage", "price", "url", "units_sold_90d",
                      "certifications", "current_description"):  # fmt: skip
            setattr(row, field, data[field])
        row.ingredients_json, row.feed_json = data["ingredients"], data
        row.rank, row.is_top_10 = ranks.get(i.sku), i.sku in ranks
        db.add(row)
    db.flush()
    return top(db)


def load(db: Session, path: Path | None, by: str = "revenue") -> list[store.Product]:
    """The ten best sellers of this file. Without a file: of the inventory loaded last, or of the
    sample inventory if there is none yet."""
    if path is None and (ten := top(db)):
        return ten
    return save(db, read(path or DATA / "seed_products.json"), by)


def top(db: Session) -> list[store.Product]:
    query = select(store.Product).where(store.Product.is_top_10).order_by(store.Product.rank)
    return list(db.scalars(query))
