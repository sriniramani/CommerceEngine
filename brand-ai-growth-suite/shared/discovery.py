"""Module 2: how shoppers ask, who leads, whom the AI engines cite, and what is trending."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from shared import pages, sites
from shared.config import Settings
from shared.net import BudgetError, CallError, event
from shared.schemas import (
    Answer,
    FeedItem,
    Hit,
    OffPage,
    PageFacts,
    ProductAttributes,
    Prompt,
    ScrapedPage,
    SearchResult,
)
from shared.services import Services

TRENDING = 3


@dataclass
class Leader:
    name: str
    url: str
    rank: int
    source: str
    facts: PageFacts
    page: ScrapedPage
    help_pages: int  # articles on the leader's site about the same topic


@dataclass
class Found:
    """Everything the audit and the writer need for one product."""

    item: FeedItem
    prompts: list[Prompt]
    ours: PageFacts
    page_source: str  # "page": our live page was read. "feed": only the feed's text is known
    leader: Leader | None
    answers: list[tuple[Prompt, Answer]] = field(default_factory=list)
    questions: list[str] = field(default_factory=list)
    related: list[str] = field(default_factory=list)
    trending: list[tuple[Hit, ScrapedPage]] = field(default_factory=list)
    off_page: OffPage = field(default_factory=OffPage)
    leader_off_page: OffPage = field(default_factory=OffPage)


def topic(item: FeedItem) -> str:
    return (item.topic or item.name).lower()


def prompts(item: FeedItem) -> list[Prompt]:
    """How shoppers look for this product. The first of each kind is put to the AI engines."""
    what, goal = topic(item), item.goal.lower()
    for_goal = f" for {goal}" if goal else ""
    base = item.ingredients[0].name.lower()
    serving = "one serving" if base == what else f"a serving of {what}"
    return [
        Prompt(text=f"best third-party tested {what}{for_goal}", kind="commercial"),
        Prompt(text=f"{what} brand comparison price per serving", kind="commercial"),
        Prompt(text=f"what does {base} do in the body?", kind="informational"),
        Prompt(text=f"how much {base} is in {serving}?", kind="informational"),
        Prompt(text=f"which {what} should I buy{for_goal}?", kind="conversational"),
        Prompt(text=f"{what}{for_goal} worth it reddit", kind="conversational"),
    ]


def keywords(item: FeedItem, related: list[str] | None = None) -> list[str]:
    what = topic(item)
    goal = [f"{what} for {item.goal.lower()}"] if item.goal else []
    extra = [r.lower() for r in related or [] if r.lower() != what][:2]
    return list(dict.fromkeys([what, *goal, f"third-party tested {what}", *extra]))


def feed_page(item: FeedItem) -> str:
    """Our page as the feed describes it, for when the real page can't be read."""
    return pages.build(item.name, "", item.current_description or item.name, None)


async def _page(services: Services, item: FeedItem) -> tuple[PageFacts, str]:
    # Reserved names have no page to read, except in the demo, which shows what was published.
    reserved = sites.host(item.url).endswith(".example")
    if not reserved or getattr(services.web, "simulated", False):
        try:
            page = await services.web.scrape(item.url)
            if page.html:
                return pages.read(page.html, item.url), "page"
        except BudgetError:
            raise
        except CallError as e:
            event("own_page_unread", sku=item.sku, error=str(e))
    return pages.read(feed_page(item), item.url), "feed"


async def _leader(services: Services, item: FeedItem, own: str) -> tuple[Leader | None, list[Hit]]:
    """The first brand's product page in the results. Forums, articles and marketplaces rank too,
    but they are not a page we can compare with product by product."""
    what = topic(item)
    seen: list[Hit] = []
    for query in (f"best {what}", f"buy {what} official site"):
        result = await services.serp.search(query, 10)
        rivals = [h for h in result.hits if not sites.same_site(h.url, own)]
        seen += rivals
        for hit in rivals:
            if not sites.is_product_page(hit.url):
                continue
            try:
                page = await services.web.scrape(hit.url, attributes=True)
            except BudgetError:
                raise
            except CallError as e:
                event("leader_page_unread", sku=item.sku, host=sites.host(hit.url), error=str(e))
                continue
            if not page.html:
                continue
            facts = pages.read(page.html, hit.url)
            stated = page.attributes.brand if page.attributes else ""
            name = stated or facts.schema_brand or sites.label(hit.url).title()
            try:
                found = await services.web.map(f"https://{sites.host(hit.url)}", what, 20)
            except BudgetError:
                raise
            except CallError:
                found = []
            articles = sum(1 for p in found if not sites.is_product_page(p.url))
            leader = Leader(name, hit.url, hit.position, result.source, facts, page, articles)
            return leader, seen
    event("no_leader", sku=item.sku)
    return None, seen


async def _off_page(services: Services, brand: str, what: str) -> OffPage:
    """How many forum, video and review pages name the brand in what the search shows of them."""
    try:
        result = await services.web.search(f'"{brand}" {what}', 10, sites.OFF_PAGE)
    except BudgetError:
        raise
    except CallError as e:
        event("off_page_unread", error=str(e))
        return OffPage()
    counts = OffPage()
    terms = set(what.split())
    for hit in result.hits:
        shown = f"{hit.title} {hit.snippet}"
        if not sites.names(shown, brand):
            continue
        group = sites.kind(hit.url)
        if group in ("forum", "video", "review"):
            setattr(counts, group, getattr(counts, group) + 1)
        counts.with_category += terms <= set(shown.lower().replace(",", " ").split())
    return counts


async def _ask(services: Services, item: FeedItem) -> list[tuple[Prompt, Answer]]:
    """One prompt of each kind to every engine. An engine that fails is left out, not counted."""
    firsts = list({p.kind: p for p in reversed(prompts(item))}.values())[::-1]
    pairs = [(p, e) for p in firsts for e in services.engines]
    replies = await asyncio.gather(*(e.ask(p.text) for p, e in pairs), return_exceptions=True)
    out = []
    for (prompt, engine), reply in zip(pairs, replies, strict=True):
        if isinstance(reply, Answer):
            out.append((prompt, reply))
        elif isinstance(reply, BudgetError) or not isinstance(reply, CallError):
            raise reply
        else:
            event("engine_failed", engine=engine.name, error=str(reply))
    return out


async def _trending(
    services: Services, item: FeedItem, own: str, skip: str, seen: list[Hit]
) -> list[tuple[Hit, ScrapedPage]]:
    """Product pages that rank for "trending" and "best seller" searches. If those only list
    articles, the other brands from the leader search are read instead."""
    result: SearchResult = await services.web.search(f"trending {topic(item)} best seller", 10)
    unique = {sites.host(h.url): h for h in reversed([*result.hits, *seen])
              if sites.is_product_page(h.url) and not sites.same_site(h.url, own)
              and sites.host(h.url) != sites.host(skip or "https://none.example")}  # fmt: skip
    hits = list(unique.values())[::-1][:TRENDING]
    found = await asyncio.gather(
        *(services.web.scrape(h.url, attributes=True) for h in hits), return_exceptions=True
    )
    out = []
    for hit, page in zip(hits, found, strict=True):
        if isinstance(page, ScrapedPage):
            page.attributes = page.attributes or ProductAttributes()
            out.append((hit, page))
        elif isinstance(page, BudgetError) or not isinstance(page, CallError):
            raise page
    return out


def named(answer: Answer, brand: str, domain: str) -> bool:
    return sites.names(answer.text, brand) or any(sites.same_site(u, domain) for u in answer.urls)


async def discover(services: Services, settings: Settings, item: FeedItem) -> Found:
    event("discover", sku=item.sku)
    what = topic(item)
    (ours, source), (leader, seen), asked, answers = await asyncio.gather(
        _page(services, item),
        _leader(services, item, settings.domain),
        services.serp.search(f"what is {what}", 10),
        _ask(services, item),
    )
    trending, off = await asyncio.gather(
        _trending(services, item, settings.domain, leader.url if leader else "", seen),
        _off_page(services, settings.brand, what),
    )
    found = Found(item, prompts(item), ours, source, leader, answers, trending=trending)
    found.off_page = off
    total = len(answers) or 1
    found.off_page.ai_share = (
        sum(named(a, settings.brand, settings.domain) for _, a in answers) / total
    )
    if leader:
        found.leader_off_page = await _off_page(services, leader.name, what)
        found.leader_off_page.ai_share = (
            sum(named(a, leader.name, sites.host(leader.url)) for _, a in answers) / total
        )
    spoken = [p.text[0].upper() + p.text[1:] for p in found.prompts if p.text.endswith("?")]
    found.questions = list(dict.fromkeys([*asked.questions, *spoken]))[:6]
    found.related = asked.related
    event("discovered", sku=item.sku, leader=leader.name if leader else None, results=len(seen),
          answers=len(answers), trending=len(trending))  # fmt: skip
    return found
