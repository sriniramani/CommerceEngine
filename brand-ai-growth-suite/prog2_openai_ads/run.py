"""Program 2: plan and draft ads for ChatGPT, then wait for approval.

python -m prog2_openai_ads.run --sku EXN-MAG-120 --budget 1500 --goal clicks
"""

from __future__ import annotations

import asyncio

from shared import ads, cli, db, research
from shared.config import Settings
from shared.discovery import topic
from shared.services import Services
from sqlalchemy import select
from sqlalchemy.engine import Engine

from prog2_openai_ads.draft import GOALS, recipe

NOTE = "ChatGPT has no public ad library. These are product pages and articles found by search."


def main(argv: list[str] | None = None) -> int:
    parser = cli.parser(__doc__ or "")
    parser.add_argument("--budget", type=float, required=True, help="US dollars in total")
    parser.add_argument("--goal", choices=sorted(GOALS), default="clicks")
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument(
        "--max-bid",
        type=float,
        default=4.0,
        help="US dollars per click, $3 to $5 to start, or per 1,000 views",
    )
    parser.add_argument("--conversion-event", default="", help="needed for conversions, ces_...")
    a = parser.parse_args(argv)
    if a.budget <= 0 or a.days < 1 or a.max_bid <= 0:
        parser.error("budget, days and max-bid must be above zero")

    async def job(services: Services, settings: Settings, engine: Engine) -> int:
        for product_id, item in cli.pick(engine, a.feed, a.sku):
            pages, talk = await asyncio.gather(
                research.product_pages(services, settings, item),
                research.mentions(services, f"ChatGPT ads example {topic(item)} supplement"),
            )
            with db.session(engine) as s:  # a product card needs an approved feed row
                query = select(db.ContentAsset.id).where(
                    db.ContentAsset.product_id == product_id, db.ContentAsset.program == "feeds",
                    db.ContentAsset.status == "published",
                )  # fmt: skip
                in_feed = s.scalar(query.limit(1)) is not None
            number = await ads.draft(
                services, settings, engine, product_id, item, program="openai_ads",
                platform="ads below answers in ChatGPT", goal=a.goal, budget=a.budget,
                clicks=(3.0, 5.0), parts=["Research questions", "Product comparisons"],
                rivals=[*pages, *talk], note=NOTE, recipe=recipe,
                options={"days": a.days, "max_bid": a.max_bid,
                         "conversion_event": a.conversion_event,
                         "feed_product": item.sku if in_feed else None},
            )  # fmt: skip
            print(f"{item.sku}: ChatGPT campaign {number} is waiting for review.")
        return 0

    return cli.run(a, job)


if __name__ == "__main__":
    raise SystemExit(main())
