"""Facebook and Instagram ads: what a model may write, and the campaign code builds from it."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field
from shared import ads
from shared.schemas import FeedItem
from shared.work import Finished, Recipe

FDA_SHORT = (
    "*This statement has not been evaluated by the FDA. This product is not intended to diagnose, "
    "treat, cure, or prevent any disease."
)
OBJECTIVES = {"traffic": ("OUTCOME_TRAFFIC", "LINK_CLICKS")}


class Hook(BaseModel):
    hook: str  # the first line, shown before "See more"
    primary_text: str
    headline: str
    description: str


class MetaAds(BaseModel):
    ads: list[Hook] = Field(min_length=3, max_length=4)
    call_to_action: Literal["LEARN_MORE", "SHOP_NOW"]
    interests_to_look_up: list[str] = Field(min_length=2, max_length=8)


TASK = """You write ads for Facebook and Instagram.

ads: 3 variations, each from a different angle, such as the form, the label or the daily habit.
hook: a first line that stops the scroll, 80 characters at most. primary_text: the rest, one to
three short sentences, 300 characters at most. headline: 40 characters at most. description: 30
characters at most. call_to_action: LEARN_MORE or SHOP_NOW. interests_to_look_up: 3 to 6 broad
interests, such as "Strength training". Never a health condition, a body type or an age.
"""


def rules(draft: BaseModel) -> list[str]:
    assert isinstance(draft, MetaAds)
    return [
        *ads.too_long("Hook", [a.hook for a in draft.ads], 80),
        *ads.too_long("Primary text", [a.primary_text for a in draft.ads], 300),
        *ads.too_long("Headline", [a.headline for a in draft.ads], 40),
        *ads.too_long("Description", [a.description for a in draft.ads], 30),
        *ads.repeated("Hook", [a.hook for a in draft.ads]),
    ]


def recipe(context: dict[str, Any]) -> Recipe:
    def finish(draft: BaseModel, item: FeedItem) -> Finished:
        assert isinstance(draft, MetaAds)
        objective, optimize = OBJECTIVES["traffic"]
        name = f"{item.name} {objective.removeprefix('OUTCOME_').lower()}"
        daily = round(context["budget"] / context["days"] * 100)  # cents
        payload = {
            "sku": item.sku,
            "campaign": {
                "name": name, "objective": objective, "status": "PAUSED",
                "special_ad_categories": [], "is_adset_budget_sharing_enabled": False,
            },
            "ad_set": {
                "name": f"{name} US 18+", "status": "PAUSED", "daily_budget": daily,
                "billing_event": "IMPRESSIONS", "optimization_goal": optimize,
                "bid_strategy": "LOWEST_COST_WITHOUT_CAP", "destination_type": "WEBSITE",
                "targeting": {
                    "geo_locations": {"countries": ["US"]},
                    "age_min": 18,  # Meta's rule for supplement ads
                    "targeting_automation": {"advantage_audience": 0},
                },
            },
            "ads": [
                {"name": f"{item.sku} {n}",
                 "message": f"{a.hook}\n\n{a.primary_text}\n\n{FDA_SHORT}",
                 "headline": a.headline, "description": a.description, "link": item.url,
                 "picture": item.image_url, "call_to_action": draft.call_to_action}
                for n, a in enumerate(draft.ads, 1)
            ],
            "interests_to_look_up": draft.interests_to_look_up,
            "advice": ["Interests are ideas. Meta needs its own interest numbers, so add them in "
                       "Ads Manager if you want them."],
        }  # fmt: skip
        shown = "\n\n".join(
            f"## Ad {n}\n\n**{a.hook}**\n\n{a.primary_text}\n\n\\{FDA_SHORT}\n\n"
            f"Headline: {a.headline}\n\nDescription: {a.description}"
            for n, a in enumerate(draft.ads, 1)
        )
        shown += (
            f"\n\n## Audience and budget\n\nUnited States, 18 and older. ${daily / 100:.2f} a day "
            f"for {context['days']} days.\n\nInterests to look up: "
            f"{', '.join(draft.interests_to_look_up)}."
        )
        return Finished(name, shown, payload)

    return ads.build(context, "meta_ads", "meta", MetaAds, TASK, finish, rules)
