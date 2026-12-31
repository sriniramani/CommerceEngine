"""Joins the modules: discover, audit, plan, write, judge, queue.

python -m aeo_engine.run --mode dry-run --limit-skus 1
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from shared import cli, db, discovery, ingest, pages, work
from shared.config import CHANNELS, Settings
from shared.net import CallError, event
from shared.schemas import FeedItem, OffPage
from shared.services import Services
from sqlalchemy import select
from sqlalchemy.engine import Engine

from aeo_engine import action_plan, audit, generator


@dataclass
class Audited:
    product_id: int
    audit_id: int
    item: FeedItem
    questions: list[str]
    keywords: list[str]


def _store(engine: Engine, settings: Settings, product_id: int, f: discovery.Found) -> Audited:
    """Score both sides and save everything that was found, in one step."""
    words = discovery.keywords(f.item, f.related)
    ours = audit.measure(audit.Seen(f.ours, f.off_page, words, f.questions))
    theirs = (
        audit.measure(audit.Seen(f.leader.facts, f.leader_off_page, words, f.questions))
        if f.leader else None
    )  # fmt: skip
    mine, other = audit.score(ours), audit.score(theirs) if theirs else None
    matrix = audit.gaps(ours, theirs)
    queries = [p.model_dump() for p in f.prompts]
    with db.session(engine) as s:
        rival = None
        if f.leader:
            seen = f.leader.page.attributes
            rival = db.CompetitorBenchmark(
                product_id=product_id, competitor_name=f.leader.name,
                competitor_url=f.leader.url, search_source=f.leader.source,
                rank_google=f.leader.rank if f.leader.source != "firecrawl" else None,
                rank_ai_share_of_voice=f.leader_off_page.ai_share,
                extracted_attributes_json=seen.model_dump() if seen else {},
                claims_json=seen.benefit_claims if seen else [],
                image_urls_json=f.leader.page.images, video_urls_json=f.leader.page.videos,
            )  # fmt: skip
            s.add(rival)
        for hit, page in f.trending:
            a = page.attributes
            assert a is not None
            s.add(
                db.TrendingIntelligence(
                    product_id=product_id, category=f.item.category,
                    product_name=a.product_name or hit.title, source_url=hit.url,
                    key_phrases_json=a.key_phrases, discovery_queries_json=queries,
                    attributes_json=a.model_dump(), image_urls_json=page.images,
                    video_urls_json=page.videos,
                )
            )  # fmt: skip
        for prompt, answer in f.answers:
            s.add(
                db.AiVisibility(
                    product_id=product_id, engine=answer.engine, prompt=prompt.text,
                    prompt_kind=prompt.kind, answer=answer.text, cited_urls_json=answer.urls,
                    names_us=discovery.named(answer, settings.brand, settings.domain),
                    names_leader=bool(f.leader) and discovery.named(
                        answer, f.leader.name, f.leader.url.split("/")[2].removeprefix("www.")
                    ),
                )
            )  # fmt: skip
        s.flush()
        row = db.Audit(
            product_id=product_id, competitor_id=rival.id if rival else None,
            seo_score=mine.seo, aeo_score=mine.aeo, geo_score=mine.geo,
            overall_score=mine.overall, competitor_overall_score=other.overall if other else None,
            competitor_scores_json=other.model_dump() if other else {},
            page_source=f.page_source, questions_json=f.questions,
            off_page_json=f.off_page.model_dump(),
            gap_matrix_json=[g.model_dump() for g in matrix],
        )  # fmt: skip
        s.add(row)
        s.flush()
        s.add_all(
            action_plan.plan(row.id, product_id, f.item, matrix, f.leader, words, settings.brand)
        )
        db.log(s, "suite", "audited", sku=f.item.sku, overall=mine.overall,
               leader=other.overall if other else None)  # fmt: skip
        return Audited(product_id, row.id, f.item, f.questions, words)


async def audit_all(
    services: Services, settings: Settings, engine: Engine, chosen: list[db.Product]
) -> list[Audited]:
    gate = asyncio.Semaphore(settings.parallel)

    async def one(p: db.Product) -> Audited | None:
        async with gate:
            item = FeedItem.model_validate(p.feed_json)
            try:
                return _store(engine, settings, p.id,
                              await discovery.discover(services, settings, item))  # fmt: skip
            except CallError as e:  # one product's failure must not lose the others
                event("audit_failed", sku=p.sku, error=str(e))
                return None

    return [a for a in await asyncio.gather(*(one(p) for p in chosen)) if a]


def latest(engine: Engine, product: db.Product) -> Audited | None:
    """The newest audit of a product, for writing content on another day."""
    with db.session(engine) as s:
        query = select(db.Audit).where(db.Audit.product_id == product.id)
        row = s.scalar(query.order_by(db.Audit.id.desc()).limit(1))
        if not row:
            return None
        task = s.scalar(select(db.ActionPlan).where(db.ActionPlan.audit_id == row.id).limit(1))
        words = task.target_keywords_json if task else []
        item = FeedItem.model_validate(product.feed_json)
        return Audited(product.id, row.id, item, row.questions_json, words)


def project(engine: Engine, a: Audited, outcome: work.Outcome) -> None:
    """Audit our drafted page with the same checks. Off-page results stay as they are today."""
    done = outcome.best.finished
    page = pages.build(done.title, done.payload["meta_description"], done.markdown, done.schema)
    with db.session(engine) as s:
        row = s.get(db.Audit, a.audit_id)
        assert row is not None
        off = OffPage.model_validate(row.off_page_json)
        seen = audit.Seen(pages.read(page, a.item.url), off, a.keywords, a.questions)
        row.projected_json = audit.score(audit.measure(seen)).model_dump()


async def write_all(
    services: Services, settings: Settings, engine: Engine, audited: list[Audited],
    channels: tuple[str, ...],
) -> list[int]:  # fmt: skip
    """Content for every accepted task. Tasks a person dismissed are skipped."""
    gate = asyncio.Semaphore(settings.parallel)
    with db.session(engine) as s:
        items = [FeedItem.model_validate(p.feed_json) for p in ingest.top(s)]

    async def one(a: Audited, channel: str) -> int | None:
        with db.session(engine) as s:
            task = s.scalar(
                select(db.ActionPlan).where(
                    db.ActionPlan.audit_id == a.audit_id, db.ActionPlan.channel == channel,
                    db.ActionPlan.status == "accepted",
                )
            )  # fmt: skip
            query = select(db.TrendingIntelligence).where(
                db.TrendingIntelligence.product_id == a.product_id
            )
            trends = list(s.scalars(query.order_by(db.TrendingIntelligence.id.desc()).limit(3)))
        if not task:
            return None
        others = [i for i in items if i.sku != a.item.sku]
        related = sorted(others, key=lambda i: i.category != a.item.category)[:4]
        stored = generator.context(a.item, settings.brand, channel, task.task_instructions,
                                   a.keywords, a.questions, related)  # fmt: skip
        async with gate:
            try:
                outcome = await work.refine(services, generator.recipe(stored))
            except CallError as e:
                event("draft_failed", sku=a.item.sku, channel=channel, error=str(e))
                return None
        images = [u for t in trends for u in t.image_urls_json][:6]
        videos = [u for t in trends for u in t.video_urls_json][:6]
        asset = work.save(engine, a.product_id, outcome, services.judge.name, task.id,
                          images, videos)  # fmt: skip
        if channel == "pdp":
            project(engine, a, outcome)
        return asset

    jobs = [one(a, c) for a in audited for c in channels]
    return [n for n in await asyncio.gather(*jobs) if n]


def main(argv: list[str] | None = None) -> int:
    parser = cli.parser(__doc__ or "", sku=False)
    parser.add_argument("--sku", default="ALL", help="one of the ten best sellers, or ALL")
    parser.add_argument("--limit-skus", type=int, default=10, help="start with 1 on a live run")
    parser.add_argument("--channels", default=",".join(CHANNELS))
    parser.add_argument("--only", choices=("audit", "content"), help="run one half")
    parser.add_argument("--rank-by", choices=("revenue", "units"), default="revenue")
    a = parser.parse_args(argv)
    channels = tuple(a.channels.split(","))
    if unknown := set(channels) - set(CHANNELS):
        parser.error(f"unknown channel: {', '.join(sorted(unknown))}")

    async def job(services: Services, settings: Settings, engine: Engine) -> int:
        with db.session(engine) as s:
            chosen = ingest.load(s, a.feed, a.rank_by)[: a.limit_skus]
            if a.sku.upper() != "ALL":
                chosen = [p for p in ingest.top(s) if p.sku.lower() == a.sku.lower()]
        if not chosen:
            raise ingest.FeedError(f"{a.sku} is not one of the ten best sellers.")
        if a.only == "content":
            audited = [x for p in chosen if (x := latest(engine, p))]
        else:
            audited = await audit_all(services, settings, engine, chosen)
        drafts = []
        if a.only != "audit":
            drafts = await write_all(services, settings, engine, audited, channels)
        print(f"{len(audited)} products audited, {len(drafts)} drafts waiting for review.")
        return 0 if len(audited) == len(chosen) else 1

    return cli.run(a, job)


if __name__ == "__main__":
    raise SystemExit(main())
