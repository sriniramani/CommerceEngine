"""Quotes from PubMed and NIH that a draft may lean on. Each was copied word for word."""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

from shared.config import DATA
from shared.schemas import Evidence, FeedItem

PATH = DATA / "evidence.json"


@lru_cache(maxsize=1)
def _all() -> dict[str, list[dict[str, Any]]]:
    return dict(json.loads(PATH.read_text(encoding="utf-8"))["evidence"])


def find(item: FeedItem) -> list[Evidence]:
    """Quotes for this product's ingredients, numbered E1, E2 and so on. Often none."""
    names = " ".join([item.topic, item.name, *(i.name for i in item.ingredients)]).lower()
    rows = [r for key, group in _all().items() if key in names for r in group]
    unique = {r["url"] + r["quote"]: r for r in rows}.values()
    return [Evidence(id=f"E{n}", **r) for n, r in enumerate(unique, 1)]
