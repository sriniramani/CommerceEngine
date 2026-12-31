"""Program 1: draft product feeds for AI engines, then wait for approval.

    python -m prog1_ai_feed_publisher.run --sku ALL --engines openai,gemini

Nothing is published here. Approve the drafts in the dashboard, which then writes and serves them.
"""

from __future__ import annotations

from shared import cli, research, strategist, work
from shared.config import Settings
from shared.schemas import FeedItem
from shared.services import Services
from sqlalchemy.engine import Engine

from prog1_ai_feed_publisher.draft import ENGINES, recipe


async def draft(
    services: Services, settings: Settings, engine: Engine, product_id: int, item: FeedItem,
    engines: list[str],
) -> int:  # fmt: skip
    rivals = await research.product_pages(services, settings, item)
    research.save(engine, "feeds", product_id, rivals)
    plan = await strategist.plan(
        services, item, settings.brand, "product feeds for ChatGPT, Google and Perplexity", rivals,
        kpis=["Products accepted by each engine", "Share of AI answers that name the brand"],
        goal="Be found and quoted correctly when shoppers ask an AI engine",
    )  # fmt: skip
    context = {
        "program": "feeds",
        "brand": settings.brand,
        "item": item.model_dump(),
        "engines": engines,
        "strategy": plan.model_dump(),
        "competitors": [r.model_dump(include={"name", "title", "price"}) for r in rivals],
    }
    outcome = await work.refine(services, recipe(context))
    images = [u for r in rivals for u in r.details.get("image_urls", [])][:6]  # type: ignore
    videos = [u for r in rivals for u in r.details.get("video_urls", [])][:6]  # type: ignore
    return work.save(engine, product_id, outcome, services.judge.name, images=images, videos=videos)


def main(argv: list[str] | None = None) -> int:
    parser = cli.parser(__doc__ or "")
    parser.add_argument("--engines", default=",".join(ENGINES))
    a = parser.parse_args(argv)
    engines = a.engines.split(",")
    if unknown := set(engines) - set(ENGINES):
        parser.error(f"unknown engine: {', '.join(sorted(unknown))}")

    async def job(services: Services, settings: Settings, engine: Engine) -> int:
        for product_id, item in cli.pick(engine, a.feed, a.sku):
            number = await draft(services, settings, engine, product_id, item, engines)
            print(f"{item.sku}: feed draft {number} is waiting for review.")
        return 0

    return cli.run(a, job)


if __name__ == "__main__":
    raise SystemExit(main())
