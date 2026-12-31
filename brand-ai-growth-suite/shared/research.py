"""Stage 1 of every ad and feed program: a snapshot of what competitors show on one platform."""

from __future__ import annotations

import re

from sqlalchemy.engine import Engine

from shared import db, sites
from shared.config import Settings
from shared.discovery import topic
from shared.net import BudgetError, CallError, event
from shared.schemas import Competitor, FeedItem, Hit, ScrapedPage
from shared.services import Services

_PRICE = re.compile(r"\$\s?\d[\d,]*(?:\.\d{2})?")


def from_hit(hit: Hit, source: str) -> Competitor:
    shown = f"{hit.title} {hit.snippet}"
    price = _PRICE.search(shown)
    return Competitor(
        name=sites.label(hit.url).title(), url=hit.url, title=hit.title,
        text=hit.snippet[:500], price=price.group() if price else "", source=source,
    )  # fmt: skip


async def product_pages(
    services: Services, settings: Settings, item: FeedItem, limit: int = 3
) -> list[Competitor]:
    """Rivals' product pages from the search results, with what each page states."""
    found = await services.serp.search(f"buy {topic(item)}", 10)
    hits = [
        h for h in found.hits
        if sites.is_product_page(h.url) and not sites.same_site(h.url, settings.domain)
    ][:limit]  # fmt: skip
    out = []
    for hit in hits:
        entry = from_hit(hit, found.source)
        try:
            page: ScrapedPage = await services.web.scrape(hit.url, attributes=True)
        except BudgetError:
            raise
        except CallError as e:
            event("rival_unread", host=sites.host(hit.url), error=str(e))
        else:
            if a := page.attributes:
                entry.name = a.brand or entry.name
                entry.price = a.price or entry.price
                entry.details = a.model_dump()
            entry.details |= {"image_urls": page.images, "video_urls": page.videos}
        out.append(entry)
    return out


async def mentions(services: Services, query: str, limit: int = 5) -> list[Competitor]:
    """Search results about ads on a platform. Signals to read, not a full list of its ads."""
    try:
        found = await services.web.search(query, limit)
    except BudgetError:
        raise
    except CallError as e:
        event("search_failed", error=str(e))
        return []
    return [from_hit(h, found.source) for h in found.hits]


def save(
    engine: Engine, program: str, product_id: int, items: list[Competitor], note: str = ""
) -> None:
    with db.session(engine) as s:
        s.add(
            db.CompetitorSnapshot(
                program=program, product_id=product_id, note=note,
                items_json=[i.model_dump() for i in items],
            )
        )  # fmt: skip
