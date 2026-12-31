"""The approval queue: what a person can do with a draft, and what happens after approval.

    pending_hitl -> approved -> published
         |  ^          |
         v  |          v
       judging      check_platform (a push failed half way, look before trying again)
         or rejected

Nothing reaches a file or a platform before ``approve``. Fixed rules run again on the exact text
that is approved, and no reason or role can override them.
"""

from __future__ import annotations

import hashlib
import hmac
import importlib
import json
import os
import re
import time
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError
from sqlalchemy import select, update
from sqlalchemy.engine import Engine
from starlette.concurrency import run_in_threadpool

from shared import db, pages, work
from shared.config import Settings
from shared.net import CallError, Http
from shared.schemas import FeedItem
from shared.services import Services
from shared.work import Recipe, WorkError

# Loaded when needed, so each program can still run on its own.
RECIPES = {
    "aeo": "aeo_engine.generator",
    "feeds": "prog1_ai_feed_publisher.draft",
    "openai_ads": "prog2_openai_ads.draft",
    "meta_ads": "prog3_meta_ads.draft",
    "google_ads": "prog4_google_ads.draft",
}
TARGETS = {"feeds": ["feed"], "openai_ads": ["openai_ads"], "meta_ads": ["meta"],
           "google_ads": ["google_ads"]}  # fmt: skip


def rebuild(context: dict[str, Any]) -> Recipe:
    made: Recipe = importlib.import_module(RECIPES[context["program"]]).recipe(context)
    return made


def _move(s: Any, asset_id: int, allowed: tuple[str, ...], to: str) -> db.ContentAsset:
    """Change the status only if it is still what we think. Two clicks can't both win."""
    row = db.ContentAsset
    done = s.execute(
        update(row).where(row.id == asset_id, row.status.in_(allowed)).values(status=to)
        .execution_options(synchronize_session=False)
    )  # fmt: skip
    asset = s.get(row, asset_id, populate_existing=True)
    if asset is None:
        raise WorkError("There is no such draft.")
    if done.rowcount != 1:
        raise WorkError(f"This draft is {asset.status.replace('_', ' ')}. Refresh the page.")
    return asset


def _last(s: Any, asset_id: int) -> db.JudgeEvaluation:
    query = select(db.JudgeEvaluation).where(db.JudgeEvaluation.asset_id == asset_id)
    return s.scalar(query.order_by(db.JudgeEvaluation.id.desc()).limit(1))


def approve(
    engine: Engine, asset_id: int, person: str, draft: dict[str, Any] | None = None,
    reason: str = "",
) -> None:  # fmt: skip
    """Approve a draft, with changes if ``draft`` is given. Fixed rules can't be overruled. The
    judge can be, with a written reason, because it is a model and can be wrong."""
    with db.session(engine) as s:
        asset = _move(s, asset_id, ("pending_hitl",), "approved")
        recipe = rebuild(asset.context_json)
        try:
            text: BaseModel = recipe.shape.model_validate(draft or asset.draft_json)
        except ValidationError as e:
            first = e.errors()[0]
            where = " ".join(str(x) for x in first["loc"])
            raise WorkError(f"{where}: {first['msg']}") from e
        if found := recipe.flags(text):
            raise WorkError("Fix this first. " + " ".join(found))
        edited = text.model_dump() != asset.draft_json
        last = _last(s, asset_id)
        doubts = [f for f in last.compliance_flags_json if f not in last.rule_flags_json]
        weak = last.overall_score < work.PASS_SCORE
        if (doubts or weak) and len(reason.strip()) < 10:
            raise WorkError("The judge did not pass this draft. Write why you approve it anyway.")
        work._apply(asset, text, recipe.complete(text))
        targets = asset.payload_json.get("targets") or TARGETS[asset.program]
        for target in targets:
            s.add(db.SyndicationQueue(asset_id=asset.id, target=target, status="approved",
                                      payload_json=asset.payload_json))  # fmt: skip
        db.log(s, person, "edited_and_approved" if edited else "approved", asset=asset_id,
               reason=reason.strip(), judge_flags=doubts, text=_digest(asset))  # fmt: skip


def _digest(asset: db.ContentAsset) -> str:
    """Seals the approved text, so the log shows exactly which version was approved."""
    text = json.dumps([asset.body_markdown, asset.payload_json, asset.schema_json_ld],
                      sort_keys=True)  # fmt: skip
    return hashlib.sha256(text.encode()).hexdigest()


def reject(engine: Engine, asset_id: int, person: str, reason: str) -> None:
    if len(reason.strip()) < 5:
        raise WorkError("Write a short reason, so the next draft can be better.")
    with db.session(engine) as s:
        _move(s, asset_id, ("pending_hitl",), "rejected")
        db.log(s, person, "rejected", asset=asset_id, reason=reason.strip())


async def regenerate(
    engine: Engine, services: Services, asset_id: int, person: str, note: str
) -> None:
    with db.session(engine) as s:
        before = s.get(db.ContentAsset, asset_id)
        was = before.status if before else ""
        asset = _move(s, asset_id, ("pending_hitl", "rejected"), "judging")
        context, first = asset.context_json, _last(s, asset_id).revision + 1
        db.log(s, person, "asked_for_new_draft", asset=asset_id, note=note.strip())
    try:
        outcome = await work.refine(services, rebuild(context), note.strip()[:1000])
    except BaseException:
        with db.session(engine) as s:
            _move(s, asset_id, ("judging",), was)
        raise
    with db.session(engine) as s:
        asset = _move(s, asset_id, ("judging",), "pending_hitl")
        best = outcome.best
        work._apply(asset, best.draft, best.finished)
        asset.revision_count = first + len(outcome.rounds) - 1
        outcome.rounds.sort(key=lambda r: r is best)
        work.record(s, asset, outcome, services.judge.name, first)
        db.log(s, "suite", "redrafted", asset=asset_id, score=best.score, flags=len(best.flags))


# --- after approval -------------------------------------------------------------------


def _sections(markdown: str) -> dict[str, str]:
    """The parts of a syndication draft, by platform."""
    parts = re.split(r"^## (LinkedIn|Medium|Substack|Quora)\s*$", markdown, flags=re.M | re.I)
    return {parts[i].lower(): parts[i + 1].strip() for i in range(1, len(parts) - 1, 2)}


def content_files(asset: db.ContentAsset) -> dict[str, str]:
    """Ready to paste or load. No other brand's picture or video is ever included."""
    p, text = asset.payload_json, asset.body_markdown
    title, about = p["title"], p["meta_description"]

    def body(data: dict[str, Any]) -> str:
        return json.dumps(data, indent=2, ensure_ascii=False) + "\n"

    if asset.channel in ("pdp", "blog"):
        out = {
            "page.html": pages.build(title, about, text, asset.schema_json_ld),
            "page.md": f"# {title}\n\n{text}\n",
            "schema.json": body(asset.schema_json_ld or {}),
        }
        if asset.channel == "pdp":
            out["shopify.json"] = body({
                "sku": p["sku"], "title": title, "descriptionHtml": pages.to_html(text),
                "seo": {"title": title, "description": about}, "status": "DRAFT",
            })  # fmt: skip
        else:
            out["wordpress.json"] = body({
                "title": title, "content": pages.to_html(text), "excerpt": about,
                "status": "draft",
            })  # fmt: skip
        return out
    if asset.channel == "youtube":
        found = re.search(r"^## Description\s*$(.*?)(?=^## )", text, re.M | re.S)
        about = found[1].strip() if found else about
        video = {"snippet": {"title": title[:100], "description": about[:5000]},
                 "status": {"privacyStatus": "private"}}  # fmt: skip
        return {"script.md": f"# {title}\n\n{text}\n", "youtube.json": body(video)}
    if asset.channel == "syndication":
        opening = text.split("## ")[0].strip()  # the disclosure
        closing = text.rsplit("\n\n", 1)[-1]  # the FDA statement
        return {
            f"{name}.md": f"# {title}\n\n{opening}\n\n{part.removesuffix(closing).strip()}\n\n"
            f"{closing}\n"
            for name, part in _sections(text).items()
        }
    return {f"{asset.channel}.md": f"# {title}\n\n{text}\n"}


def _files(asset: db.ContentAsset) -> dict[str, str]:
    if asset.program == "aeo":
        return content_files(asset)
    module = RECIPES[asset.program].replace(".draft", ".deliver")
    made: dict[str, str] = importlib.import_module(module).files(asset.payload_json)
    return made


def _folder(settings: Settings, asset: db.ContentAsset) -> Path:
    mode = "live" if settings.live else "demo"
    sku = re.sub(r"[^\w-]", "-", str(asset.context_json["item"]["sku"]))
    return settings.output / mode / asset.program / f"{sku}-{asset.channel}-{asset.id}"


def export(engine: Engine, settings: Settings, asset_id: int, person: str) -> str:
    """Write the approved draft to files. For a feed this is also what publishes it."""
    from prog1_ai_feed_publisher import publish

    with db.session(engine) as s:
        asset = s.get(db.ContentAsset, asset_id)
        if asset is None or asset.status not in ("approved", "published"):
            raise WorkError("Only an approved draft can be exported.")
        if asset.program == "feeds":
            asset.status = "published"
            s.flush()
            folder = settings.output / ("live" if settings.live else "demo") / "feeds"
            site = f"https://{settings.domain}"
            publish.write(s, folder, settings.brand, site)
            state = "published"
        else:
            folder, state = _folder(settings, asset), "exported"
            folder.mkdir(parents=True, exist_ok=True)
            for name, text in _files(asset).items():
                (folder / name).write_text(text, encoding="utf-8", newline="\n")
        for row in s.scalars(select(db.SyndicationQueue).where(
            db.SyndicationQueue.asset_id == asset_id)):  # fmt: skip
            if row.status != "published":
                row.status, row.exported_to = state, str(folder)
        db.log(s, person, state, asset=asset_id, program=asset.program, text=_digest(asset))
        return str(folder)


def _may_push(settings: Settings, asset: db.ContentAsset) -> None:
    if FeedItem.model_validate(asset.context_json["item"]).simulated:
        raise WorkError("This is a simulated product. It can be exported but never sent.")
    if not settings.live:
        raise WorkError("This is the demo. Start the dashboard with --mode live to send anything.")


def _need(*names: str) -> list[str]:
    if gone := [n for n in names if not os.environ.get(n)]:
        raise WorkError(f"Set {', '.join(gone)} first. See .env.example.")
    return [os.environ[n] for n in names]


async def _push(settings: Settings, http: Http, asset: db.ContentAsset) -> dict[str, Any]:
    p = asset.payload_json
    if asset.program == "openai_ads":
        from prog2_openai_ads.deliver import OpenAIAds

        (key,) = _need("OPENAI_ADS_API_KEY")
        if os.environ.get("OPENAI_ADS_SUPPLEMENTS_APPROVED", "").lower() != "yes":
            raise WorkError(
                "OpenAI lets supplement ads run only for US advertisers it has approved. When it "
                "has approved yours, set OPENAI_ADS_SUPPLEMENTS_APPROVED=yes."
            )
        if p["campaign"]["bidding_type"] == "conversions" and not p["campaign"].get(
            "conversion_event_setting_ids"
        ):
            raise WorkError("A conversions campaign needs --conversion-event.")
        return await OpenAIAds(http, key).push(p, f"asset-{asset.id}")
    if asset.program == "meta_ads":
        from prog3_meta_ads.deliver import MetaAds

        token, page = _need("META_SYSTEM_USER_TOKEN", "META_PAGE_ID")
        return await MetaAds(http, token).push(p, asset.context_json["ad_account"], page)
    if asset.program == "google_ads":
        from prog4_google_ads.deliver import push

        names = ("developer_token", "client_id", "client_secret", "refresh_token")
        values = _need(*(f"GOOGLE_ADS_{n.upper()}" for n in names))
        login = os.environ.get("GOOGLE_ADS_LOGIN_CUSTOMER_ID", "").replace("-", "")
        config = dict(zip(names, values, strict=True)) | ({"login_customer_id": login} if login
                                                          else {})  # fmt: skip
        return await run_in_threadpool(push, p, asset.context_json["customer_id"], config)
    if asset.program == "aeo" and asset.channel in ("pdp", "blog"):
        if not settings.webhook_url or not settings.webhook_secret:
            raise WorkError("Set GROWTH_WEBHOOK_URL and GROWTH_WEBHOOK_SECRET first.")
        body = {"asset": asset.id, "channel": asset.channel, "files": content_files(asset),
                "sent_at": int(time.time())}  # fmt: skip
        text = json.dumps(body, sort_keys=True).encode()
        seal = hmac.new(settings.webhook_secret.encode(), text, hashlib.sha256).hexdigest()
        await http.post(settings.webhook_url, {"payload": text.decode(), "signature": seal}, {})
        return {"webhook": "accepted"}
    raise WorkError("This channel has no automatic posting. Export it and post it yourself.")


async def push(
    engine: Engine, settings: Settings, asset_id: int, person: str, http: Http | None = None
) -> dict[str, Any]:
    """Send an approved draft to its platform. Campaigns arrive paused. If a push stops half way,
    the draft is locked until a person has looked at the platform."""
    with db.session(engine) as s:
        found = s.get(db.ContentAsset, asset_id)
        if found is None:
            raise WorkError("There is no such draft.")
        _may_push(settings, found)
        asset = _move(s, asset_id, ("approved",), "publishing")
    owned = http or Http(settings.max_calls)
    try:
        made = await _push(settings, owned, asset)
    except WorkError:  # stopped before anything was sent
        with db.session(engine) as s:
            _move(s, asset_id, ("publishing",), "approved")
        raise
    except BaseException as e:
        with db.session(engine) as s:
            _move(s, asset_id, ("publishing",), "check_platform")
            db.log(s, person, "push_failed", asset=asset_id, error=type(e).__name__,
                   made=getattr(e, "made", {}))  # fmt: skip
        if isinstance(e, CallError):
            raise WorkError(f"{e} Look at the platform before you try again.") from e
        raise
    finally:
        if http is None:
            await owned.__aexit__()
    with db.session(engine) as s:
        _move(s, asset_id, ("publishing",), "published")
        for row in s.scalars(select(db.SyndicationQueue).where(
            db.SyndicationQueue.asset_id == asset_id)):  # fmt: skip
            row.status = "published"
        db.log(s, person, "pushed", asset=asset_id, made=made)
    return made


def checked(engine: Engine, asset_id: int, person: str) -> None:
    """A person looked at the platform after a failed push and allows another try."""
    with db.session(engine) as s:
        _move(s, asset_id, ("check_platform",), "approved")
        db.log(s, person, "platform_checked", asset=asset_id)


def posted(engine: Engine, asset_id: int, person: str, url: str) -> None:
    """A person posted an exported draft by hand."""
    if url and not re.fullmatch(r"https://\S{4,500}", url):
        raise WorkError("The address must start with https://.")
    with db.session(engine) as s:
        _move(s, asset_id, ("approved",), "published")
        for row in s.scalars(select(db.SyndicationQueue).where(
            db.SyndicationQueue.asset_id == asset_id)):  # fmt: skip
            row.status = "published"
        db.log(s, person, "posted_by_hand", asset=asset_id, url=url)
