"""ChatGPT ads: what a model may write, and the campaign code builds from it."""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field
from shared import ads
from shared.schemas import FeedItem
from shared.work import Finished, Recipe

MICROS = 1_000_000
GOALS = {  # goal: campaign bidding_type, billing event, bid strategy
    "views": ("impressions", "impression", "fixed_bid"),
    "clicks": ("clicks", "click", "fixed_bid"),
    "conversions": ("conversions", "click", "maximize_conversions"),
}


class Card(BaseModel):
    title: str
    body: str


class ChatAds(BaseModel):
    context_hints: list[str] = Field(min_length=3, max_length=8)
    ads: list[Card] = Field(min_length=3, max_length=4)


TASK = """You write ads that appear below answers in ChatGPT.

context_hints: 4 to 6 descriptions, 6 to 20 words each, of what someone is researching or comparing
when this product would be useful, such as "comparing forms of magnesium and how gentle they are".
They are not keywords and never mention a place, an age or a health condition.
ads: 3 variations. title: benefit first, 16 to 24 characters, never over 50. body: 32 to 48
characters, never over 100. Calm and factual, because the reader is in the middle of a conversation.
"""


def rules(draft: BaseModel) -> list[str]:
    assert isinstance(draft, ChatAds)
    titles, bodies = [a.title for a in draft.ads], [a.body for a in draft.ads]
    out = ads.too_long("Title", titles, 50) + ads.too_long("Description", bodies, 100)
    out += [f'Title is under 3 characters: "{t}"' for t in titles if len(t) < 3]
    out += ads.repeated("Title", titles)
    out += [f'Context hint reads like a keyword: "{h}"' for h in draft.context_hints
            if len(h.split()) < 5]  # fmt: skip
    return out


def advice(draft: BaseModel) -> list[str]:
    """Lengths that work best. A person may approve others."""
    assert isinstance(draft, ChatAds)
    out = []
    for a in draft.ads:
        if not 16 <= len(a.title) <= 24:
            out.append(f'"{a.title}" has {len(a.title)} characters. 16 to 24 work best.')
        if not 32 <= len(a.body) <= 48:
            out.append(f'"{a.body}" has {len(a.body)} characters. 32 to 48 work best.')
    return out


def recipe(context: dict[str, Any]) -> Recipe:
    def finish(draft: BaseModel, item: FeedItem) -> Finished:
        assert isinstance(draft, ChatAds)
        kind, event, strategy = GOALS[context["goal"]]
        daily = round(context["budget"] / context["days"] * MICROS)
        bid: dict[str, Any] = {"billing_event_type": event, "strategy": strategy}
        if strategy == "fixed_bid":
            bid["max_bid_micros"] = round(context["max_bid"] * MICROS)
        name = re.sub(r"\s+", " ", f"{item.name} {context['goal']}")
        campaign: dict[str, Any] = {
            "name": name, "status": "paused", "bidding_type": kind,
            "budget": {"daily_spend_limit_micros": daily},
            "targeting": {"locations": {"countries": ["US"]}},  # supplements: US only
        }  # fmt: skip
        if context.get("conversion_event"):
            campaign["conversion_event_setting_ids"] = [context["conversion_event"]]
        payload = {
            "sku": item.sku,
            "campaign": campaign,
            "ad_group": {
                "name": item.topic or item.name, "status": "paused",
                "context_hints": draft.context_hints, "bidding_config": bid,
            },
            "ads": [
                {"name": f"{item.sku} {n}", "status": "paused",
                 "creative": {"type": "chat_card", "title": a.title, "body": a.body,
                              "target_url": item.url}}
                for n, a in enumerate(draft.ads, 1)
            ],
            "image_url": item.image_url,
            "images_needed": ["1200 x 1200 (square)", "1200 x 675 (wide)"],
            "feed_product": context.get("feed_product"),
        }  # fmt: skip
        cards = "\n\n".join(f"**{a.title}**\n\n{a.body}" for a in draft.ads)
        hints = "\n".join(f"- {h}" for h in draft.context_hints)
        shown = f"## Ads\n\n{cards}\n\n## Context hints\n\n{hints}\n\n"
        shown += f"## Budget\n\n${daily / MICROS:.2f} a day for {context['days']} days"
        if "max_bid_micros" in bid:
            shown += f", at most ${context['max_bid']:.2f} per {event}"
            shown += "." if event == "click" else " (cost for 1,000 views)."
        else:
            shown += ". OpenAI sets the bids."
        return Finished(name, shown, payload)

    return ads.build(context, "openai_ads", "chatgpt", ChatAds, TASK, finish, rules, advice)
