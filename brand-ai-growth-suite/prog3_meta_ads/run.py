"""Program 3: plan and draft Facebook and Instagram ads, then wait for approval.

python -m prog3_meta_ads.run --sku EXN-CRE-300 --ad-account act_1234567890 --mode dry-run
python -m prog3_meta_ads.run --insights 2026-11-01 2026-11-30 --ad-account act_... --mode live
"""

from __future__ import annotations

import asyncio
import json
import os
from datetime import date

from shared import ads, cli, research
from shared.config import Settings, SettingsError
from shared.discovery import topic
from shared.net import CallError, Http, event
from shared.schemas import Competitor
from shared.services import Services
from sqlalchemy.engine import Engine

from prog3_meta_ads import deliver
from prog3_meta_ads.draft import recipe

NOTE = (
    "Meta's Ad Library API shows ordinary ads only if they ran in the EU or UK. US ads can be "
    "seen on its website, so look there before you approve."
)


async def _library(settings: Settings, words: str) -> list[Competitor]:
    """Rivals' active ads, if a Meta token is set. Failing here must not stop the draft."""
    if not settings.live or not settings.keys["meta"]:
        return []
    async with Http(settings.max_calls) as http:
        try:
            found = await deliver.MetaAds(http, settings.keys["meta"]).library(
                words, os.environ.get("META_LIBRARY_COUNTRIES", "DE,FR,IE").split(",")
            )
        except CallError as e:
            event("ad_library_failed", error=str(e))
            return []
    return [
        Competitor(
            name=r.get("page_name", ""), url="https://www.facebook.com/ads/library/",
            title=" ".join(r.get("ad_creative_link_titles", [])[:1]),
            text=" ".join(r.get("ad_creative_bodies", [])[:1])[:500], source="meta ad library",
        )
        for r in found
    ]  # fmt: skip


def _insights(a: object) -> int:
    since, until = (date.fromisoformat(d) for d in a.insights)  # type: ignore[attr-defined]

    async def job(_: Services, settings: Settings, __: Engine) -> int:
        if not settings.live or not settings.keys["meta"]:
            raise SettingsError("Results need --mode live and META_SYSTEM_USER_TOKEN.")
        async with Http(settings.max_calls) as http:
            api = deliver.MetaAds(http, settings.keys["meta"])
            rows = await api.insights(a.ad_account, since, until)  # type: ignore[attr-defined]
        print(json.dumps(rows, indent=2))
        return 0

    return cli.run(a, job)  # type: ignore[arg-type]


def main(argv: list[str] | None = None) -> int:
    parser = cli.parser(__doc__ or "", sku=False)
    parser.add_argument("--sku", help="one product, or ALL for the ten best sellers")
    parser.add_argument("--ad-account", help="or set META_AD_ACCOUNT_ID")
    parser.add_argument("--budget", type=float, default=900.0, help="US dollars in total")
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--insights", nargs=2, metavar=("SINCE", "UNTIL"),
                        help="print past results instead of drafting")  # fmt: skip
    a = parser.parse_args(argv)
    if a.budget <= 0 or a.days < 1:
        parser.error("budget and days must be above zero")
    try:
        given = a.ad_account or cli.setting("META_AD_ACCOUNT_ID", a.mode)
        a.ad_account = deliver.account(given or ("0" * 10 if a.mode == "dry-run" else ""))
        if a.insights:
            return _insights(a)
    except ValueError as e:
        parser.error(str(e))
    if not a.sku:
        parser.error("--sku is needed")

    async def job(services: Services, settings: Settings, engine: Engine) -> int:
        for product_id, item in cli.pick(engine, a.feed, a.sku):
            found = await asyncio.gather(
                _library(settings, topic(item)),
                research.product_pages(services, settings, item),
                research.mentions(services, f"{topic(item)} supplement Facebook ad examples hooks"),
            )
            number = await ads.draft(
                services, settings, engine, product_id, item, program="meta_ads",
                platform="Facebook and Instagram feed ads", goal="traffic", budget=a.budget,
                clicks=(0.8, 2.5), parts=["Learn about the product", "Compare labels"],
                rivals=[r for group in found for r in group], note=NOTE, recipe=recipe,
                options={"days": a.days, "ad_account": a.ad_account},
            )  # fmt: skip
            print(f"{item.sku}: Meta campaign {number} is waiting for review.")
        return 0

    return cli.run(a, job)


if __name__ == "__main__":
    raise SystemExit(main())
