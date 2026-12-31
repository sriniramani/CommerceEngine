"""Program 4: plan and draft Google Search and Performance Max ads, then wait for approval.

python -m prog4_google_ads.run --sku EXN-DK2-060 --customer-id 123-456-7890 --mode dry-run
"""

from __future__ import annotations

import asyncio

from shared import ads, cli, db, ingest, research
from shared.config import Settings
from shared.discovery import topic
from shared.schemas import FeedItem
from shared.services import Services
from sqlalchemy import select
from sqlalchemy.engine import Engine

from prog4_google_ads.deliver import customer
from prog4_google_ads.draft import recipe


def sitelinks(others: list[FeedItem]) -> list[dict[str, str]]:
    """Other best sellers whose short name fits Google's 25 characters."""
    short = [(topic(i).capitalize(), i.url) for i in others]
    return [{"text": t, "url": u} for t, u in short if len(t) <= 25][:4]


def main(argv: list[str] | None = None) -> int:
    parser = cli.parser(__doc__ or "")
    parser.add_argument("--customer-id", help="or set GOOGLE_ADS_CUSTOMER_ID")
    parser.add_argument("--budget", type=float, default=1500.0, help="US dollars in total")
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--max-bid", type=float, default=2.0, help="US dollars per click")
    a = parser.parse_args(argv)
    if a.budget <= 0 or a.days < 1 or a.max_bid <= 0:
        parser.error("budget, days and max-bid must be above zero")
    try:
        given = a.customer_id or cli.setting("GOOGLE_ADS_CUSTOMER_ID", a.mode)
        number_id = customer(given or ("0" * 10 if a.mode == "dry-run" else ""))
    except ValueError as e:
        parser.error(str(e))

    async def job(services: Services, settings: Settings, engine: Engine) -> int:
        for product_id, item in cli.pick(engine, a.feed, a.sku):
            pages, shopping, results = await asyncio.gather(
                research.product_pages(services, settings, item),
                services.serp.shopping(f"{topic(item)} supplement", 8),
                services.serp.search(f"{topic(item)} supplement", 8),
            )
            seen = [research.from_hit(h, results.source) for h in results.hits]
            with db.session(engine) as s:
                others = [FeedItem.model_validate(p.feed_json) for p in ingest.top(s)
                          if p.id != product_id]  # fmt: skip
                query = select(db.ContentAsset.id).where(
                    db.ContentAsset.product_id == product_id, db.ContentAsset.program == "feeds",
                    db.ContentAsset.status == "published",
                )  # fmt: skip
                in_feed = s.scalar(query.limit(1)) is not None
            number = await ads.draft(
                services, settings, engine, product_id, item, program="google_ads",
                platform="Google Search and Performance Max", goal="sales", budget=a.budget,
                clicks=(a.max_bid / 2, a.max_bid), parts=["Search", "Performance Max"],
                rivals=[*pages, *shopping, *seen], recipe=recipe,
                note="Search results and shopping prices. Paid ads are not in this data.",
                options={"days": a.days, "max_bid": a.max_bid, "customer_id": number_id,
                         "in_feed": in_feed, "sitelinks": sitelinks(others)},
            )  # fmt: skip
            print(f"{item.sku}: Google campaign {number} is waiting for review.")
        return 0

    return cli.run(a, job)


if __name__ == "__main__":
    raise SystemExit(main())
