"""Google Search and Performance Max ads: what a model may write, and what code builds from it."""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field
from shared import ads
from shared.schemas import FeedItem
from shared.work import Finished, Recipe

MICROS = 1_000_000
HEADLINES, DESCRIPTIONS = 15, 4
# Always excluded: free samples, jobs, homework and searches about illness or medicine.
NEGATIVES = ("free", "jobs", "wikipedia", "side effects", "lawsuit", "recall", "overdose",
             "for dogs",              "prescription", "cure", "treatment")  # fmt: skip


class GoogleAds(BaseModel):
    headlines: list[str] = Field(min_length=3, max_length=20)
    descriptions: list[str] = Field(min_length=2, max_length=6)
    long_headlines: list[str] = Field(min_length=1, max_length=5)
    keywords: list[str] = Field(min_length=3, max_length=20)
    negative_keywords: list[str] = Field(max_length=20)
    callouts: list[str] = Field(min_length=2, max_length=8)


TASK = f"""You write Google Search ads and Performance Max text.

headlines: exactly {HEADLINES}, all different, 30 characters at most, no "!". Mix the product name,
the amount, the form, the use and the brand, so that any three make sense together.
descriptions: exactly {DESCRIPTIONS}, 90 characters at most. long_headlines: 2 to 4, 90 characters
at most. keywords: 6 to 12 phrases shoppers type for this product, no brand names, no diseases.
negative_keywords: words for searches that don't fit. callouts: 4 facts of at most 25 characters.
"""


def rules(draft: BaseModel) -> list[str]:
    assert isinstance(draft, GoogleAds)
    out = [
        *ads.too_long("Headline", draft.headlines, 30),
        *ads.too_long("Description", draft.descriptions, 90),
        *ads.too_long("Long headline", draft.long_headlines, 90),
        *ads.too_long("Callout", draft.callouts, 25),
        *ads.too_long("Keyword", draft.keywords, 80),
        *ads.repeated("Headline", draft.headlines),
        *ads.repeated("Description", draft.descriptions),
    ]
    if len(draft.headlines) != HEADLINES:
        out.append(f"There are {len(draft.headlines)} headlines. Write {HEADLINES}.")
    if len(draft.descriptions) != DESCRIPTIONS:
        out.append(f"There are {len(draft.descriptions)} descriptions. Write {DESCRIPTIONS}.")
    out += [f'Google allows no "!" in a headline: "{h}"' for h in draft.headlines if "!" in h]
    out += [f'Keyword has a character Google refuses: "{k}"' for k in draft.keywords
            if re.search(r"[!@%,*(){}<>;~`|=^]", k) or len(k.split()) > 10]  # fmt: skip
    return out


def recipe(context: dict[str, Any]) -> Recipe:
    def finish(draft: BaseModel, item: FeedItem) -> Finished:
        assert isinstance(draft, GoogleAds)
        daily = round(context["budget"] / context["days"] * MICROS / 10_000) * 10_000  # whole cents
        blocked = sorted({n.lower() for n in [*draft.negative_keywords, *NEGATIVES]})
        name = f"{item.name} search"
        payload = {
            "sku": item.sku,
            "campaign": {"name": name, "status": "PAUSED", "daily_budget_micros": daily,
                         "country": "US", "language": "en",
                         "max_cpc_micros": round(context["max_bid"] * MICROS)},
            "ad_group": item.topic or item.name,
            "keywords": [k.lower() for k in draft.keywords],
            "negative_keywords": blocked,
            "ad": {"headlines": draft.headlines, "descriptions": draft.descriptions,
                   "final_url": item.url},
            "callouts": draft.callouts,
            "sitelinks": context["sitelinks"],  # real pages from the feed, not written by a model
            "performance_max": {
                "asset_group": item.name, "final_url": item.url,
                "headlines": draft.headlines, "long_headlines": draft.long_headlines,
                "descriptions": draft.descriptions, "business_name": context["brand"][:25],
                "listing_filter_item_id": item.sku,
                "feed": "google.xml from program 1, linked in Merchant Center",
                "images_needed": ["1200 x 628", "1200 x 1200", "logo 1200 x 1200"],
            },
            "feed_ready": context["in_feed"],
            "advice": [] if context["in_feed"] else
            ["Performance Max needs this product in an approved feed from program 1 first."],
        }  # fmt: skip

        def listed(title: str, rows: list[str]) -> str:
            return f"## {title}\n\n" + "\n".join(f"- {r}" for r in rows)

        links = [f"{x['text']}: {x['url']}" for x in context["sitelinks"]]
        shown = "\n\n".join([
            listed("Headlines", draft.headlines), listed("Descriptions", draft.descriptions),
            listed("Long headlines, for Performance Max", draft.long_headlines),
            listed("Keywords", draft.keywords), listed("Excluded searches", blocked),
            listed("Callouts", draft.callouts), listed("Links under the ad", links),
            f"## Budget\n\n${daily / MICROS:.2f} a day for {context['days']} days, at most "
            f"${context['max_bid']:.2f} per click.",
        ])  # fmt: skip
        return Finished(name, shown, payload)

    return ads.build(context, "google_ads", "google", GoogleAds, TASK, finish, rules)
