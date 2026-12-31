"""The review dashboard's web service.

    python -m shared.hitl_ui --mode dry-run      # http://127.0.0.1:8095

Sign in with your own name and the review key. Your name goes into the log beside every decision.
Only the published feeds, under /feeds/, are open to everyone.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import os
import secrets
import subprocess
import sys
from collections import Counter
from collections.abc import Awaitable, Callable, Iterable
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import select

from shared import cli, db, demo, queue, services, sites
from shared.config import PROGRAMS, SUITE, Settings, SettingsError, load
from shared.net import CallError, Http
from shared.work import WorkError

DASHBOARD = SUITE / "dashboard" / "out"
HEADERS = {
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'self'; script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline'; img-src 'self' data: https:; frame-ancestors 'none'",
}
MODULES = {
    "aeo": "aeo_engine.run", "feeds": "prog1_ai_feed_publisher.run",
    "openai_ads": "prog2_openai_ads.run", "meta_ads": "prog3_meta_ads.run",
    "google_ads": "prog4_google_ads.run",
}  # fmt: skip
OPTIONS = {
    "aeo": {"limit-skus", "channels", "only"}, "feeds": {"engines"},
    "openai_ads": {"budget", "goal", "days", "max-bid", "conversion-event"},
    "meta_ads": {"ad-account", "budget", "days"},
    "google_ads": {"customer-id", "budget", "days", "max-bid"},
}  # fmt: skip


class Approve(BaseModel):
    draft: dict[str, Any] | None = None
    reason: str = Field(default="", max_length=1000)


class Note(BaseModel):
    text: str = Field(default="", max_length=1000)


class Run(BaseModel):
    program: str
    sku: str = Field(default="ALL", pattern=r"^\w[\w.-]{0,39}$")
    options: dict[str, str] = {}


def _person(request: Request, key: str) -> str:
    """The signed-in name, or "" if the key is wrong."""
    kind, _, coded = request.headers.get("authorization", "").partition(" ")
    try:
        name, _, given = base64.b64decode(coded, validate=True).decode().partition(":")
    except (binascii.Error, UnicodeDecodeError):
        return ""
    right = kind.lower() == "basic" and secrets.compare_digest(given.encode(), key.encode())
    return name.strip()[:80] if right else ""


def _asset_row(a: db.ContentAsset, sku: str, e: db.JudgeEvaluation) -> dict[str, Any]:
    return {
        "id": a.id, "sku": sku, "program": a.program, "channel": a.channel, "title": a.title,
        "status": a.status, "score": e.overall_score, "flags": e.compliance_flags_json,
        "rewrites": a.revision_count, "updated_at": a.updated_at.isoformat(),
    }  # fmt: skip


def _short(settings: Settings, folder: str) -> str:
    """The folder from the output folder on, so a shared screen shows no user name."""
    base = settings.output.resolve().parent
    path = Path(folder).resolve()
    return path.relative_to(base).as_posix() if folder and path.is_relative_to(base) else folder


def _by_day(rows: Iterable[tuple[datetime, dict[str, float | None]]]) -> list[dict[str, Any]]:
    """The average of each number per day, oldest first."""
    days: dict[str, list[dict[str, float | None]]] = {}
    for at, numbers in rows:
        days.setdefault(at.date().isoformat(), []).append(numbers)
    out = []
    for day, found in sorted(days.items()):
        line: dict[str, Any] = {"day": day}
        for name in found[0]:
            known = [n for f in found if (n := f[name]) is not None]
            line[name] = round(sum(known) / len(known), 1) if known else None
        out.append(line)
    return out


def _history(audits: Iterable[db.Audit]) -> list[dict[str, Any]]:
    return _by_day(
        (a.created_at, {"ours": a.overall_score, "leader": a.competitor_overall_score})
        for a in audits
    )


def create_app(settings: Settings, key: str) -> FastAPI:
    engine = db.migrate(settings)
    app = FastAPI(title="Growth suite", docs_url=None, redoc_url=None, openapi_url=None)
    running: dict[str, Any] = {"busy": False, "last": None}

    @app.middleware("http")
    async def guard(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        path = request.url.path
        if not (path.startswith("/feeds/") or path == "/healthz"):
            request.state.person = _person(request, key)
            if not request.state.person:
                return PlainTextResponse(
                    "Sign in with your name and the review key.", 401,
                    {"WWW-Authenticate": 'Basic realm="Growth suite", charset="UTF-8"', **HEADERS},
                )  # fmt: skip
            # The browser sends the key by itself, so another site must not be able to post here.
            origin = request.headers.get("origin", "")
            if request.method not in ("GET", "HEAD") and (
                urlsplit(origin).netloc != request.headers.get("host")
                or request.headers.get("content-type", "").split(";")[0] != "application/json"
            ):
                return JSONResponse({"detail": "Use the dashboard."}, 403, HEADERS)
        response = await call_next(request)
        response.headers.update(HEADERS)
        return response

    @app.exception_handler(WorkError)
    async def refused(_: Request, e: WorkError) -> JSONResponse:
        return JSONResponse({"detail": str(e)}, 409)

    @app.exception_handler(CallError)
    async def outside(_: Request, e: CallError) -> JSONResponse:
        return JSONResponse({"detail": str(e)}, 502)

    @app.get("/healthz")
    def health() -> dict[str, bool]:
        return {"ok": True}

    @app.get("/api/overview")
    def overview(request: Request) -> dict[str, Any]:
        with db.session(engine) as s:
            every = list(s.scalars(select(db.Audit).order_by(db.Audit.id)))
            audits = {a.product_id: a for a in every}
            first = {a.product_id: a.overall_score for a in reversed(every)}
            rivals = {c.id: c for c in s.scalars(select(db.CompetitorBenchmark))}
            products = []
            for p in s.scalars(
                select(db.Product).where(db.Product.is_top_10).order_by(db.Product.rank)
            ):
                a = audits.get(p.id)
                rival = rivals.get(a.competitor_id) if a and a.competitor_id else None
                products.append({
                    "sku": p.sku, "name": p.name, "rank": p.rank, "units": p.units_sold_90d,
                    "price": p.price, "leader": rival.competitor_name if rival else None,
                    "ours": {"seo": a.seo_score, "aeo": a.aeo_score, "geo": a.geo_score,
                             "overall": a.overall_score} if a else None,
                    "theirs": a.competitor_scores_json or None if a else None,
                    "projected": a.projected_json if a else None,
                    "change": round(a.overall_score - first[p.id], 1) if a else None,
                })  # fmt: skip
            status = Counter(s.scalars(select(db.ContentAsset.status)))
            return {
                "mode": "live" if settings.live else "demo", "brand": settings.brand,
                "person": request.state.person, "programs": PROGRAMS, "products": products,
                "progress": _history(every),
                "status": status, "log_intact": db.intact(s),
            }  # fmt: skip

    @app.get("/api/products/{sku}")
    def product(sku: str) -> dict[str, Any]:
        with db.session(engine) as s:
            p = s.scalar(select(db.Product).where(db.Product.sku == sku))
            if not p:
                raise HTTPException(404, "There is no such product.")
            query = select(db.Audit).where(db.Audit.product_id == p.id)
            a = s.scalar(query.order_by(db.Audit.id.desc()).limit(1))
            if not a:
                raise HTTPException(404, "This product has not been audited yet.")
            rival = s.get(db.CompetitorBenchmark, a.competitor_id) if a.competitor_id else None
            past = s.scalars(select(db.Audit).where(db.Audit.product_id == p.id))
            trends = s.scalars(
                select(db.TrendingIntelligence)
                .where(db.TrendingIntelligence.product_id == p.id)
                .order_by(db.TrendingIntelligence.id.desc()).limit(3)
            )  # fmt: skip
            return {
                "sku": p.sku, "name": p.name, "page_source": a.page_source,
                "progress": _history(past),
                "gaps": a.gap_matrix_json, "questions": a.questions_json,
                "ours": {"seo": a.seo_score, "aeo": a.aeo_score, "geo": a.geo_score,
                         "overall": a.overall_score},
                "theirs": a.competitor_scores_json or None, "projected": a.projected_json,
                "leader": {
                    "name": rival.competitor_name, "url": rival.competitor_url,
                    "google_rank": rival.rank_google, "source": rival.search_source,
                    "ai_share": rival.rank_ai_share_of_voice,
                    "attributes": rival.extracted_attributes_json,
                } if rival else None,
                "trending": [
                    {"name": t.product_name, "url": t.source_url, "phrases": t.key_phrases_json,
                     "attributes": t.attributes_json, "images": t.image_urls_json,
                     "videos": t.video_urls_json}
                    for t in trends
                ],
            }  # fmt: skip

    @app.get("/api/actions")
    def actions() -> list[dict[str, Any]]:
        with db.session(engine) as s:
            newest = {a.product_id: a.id for a in s.scalars(select(db.Audit).order_by(db.Audit.id))}
            rows = s.execute(
                select(db.ActionPlan, db.Product.sku, db.Product.name)
                .join(db.Product, db.Product.id == db.ActionPlan.product_id)
                .where(db.ActionPlan.audit_id.in_(newest.values()))
                .order_by(db.ActionPlan.expected_lift.desc(), db.ActionPlan.id)
            )  # fmt: skip
            return [
                {"id": a.id, "sku": sku, "product": name, "channel": a.channel,
                 "priority": a.priority, "lift": a.expected_lift, "title": a.task_title,
                 "steps": a.task_instructions, "keywords": a.target_keywords_json,
                 "status": a.status}
                for a, sku, name in rows
            ]  # fmt: skip

    @app.post("/api/actions/{number}/{status}")
    def set_action(number: int, status: str, request: Request) -> dict[str, bool]:
        with db.session(engine) as s:
            a = s.get(db.ActionPlan, number)
            allowed = {"accepted", "dismissed"} if a and a.status != "needs_person" else {"done"}
            if not a or status not in allowed:
                raise WorkError("That change is not possible for this task.")
            a.status = status
            db.log(s, request.state.person, f"task_{status}", task=number, title=a.task_title)
        return {"ok": True}

    @app.get("/api/visibility")
    def visibility() -> dict[str, Any]:
        """Who the AI engines name and which pages they cite, over the newest questions."""
        with db.session(engine) as s:
            rows = list(s.execute(
                select(db.AiVisibility, db.Product.sku)
                .join(db.Product, db.Product.id == db.AiVisibility.product_id)
                .order_by(db.AiVisibility.id)
            ))  # fmt: skip
        newest = {(v.product_id, v.engine, v.prompt): (v, sku) for v, sku in rows}.values()
        engines: dict[str, dict[str, int]] = {}
        cited: dict[str, dict[str, Any]] = {}
        for v, sku in newest:
            e = engines.setdefault(v.engine, {"answers": 0, "us": 0, "leader": 0})
            e["answers"] += 1
            e["us"] += v.names_us
            e["leader"] += v.names_leader
            for url in v.cited_urls_json:
                c = cited.setdefault(
                    url,
                    {
                        "url": url,
                        "site": sites.host(url),
                        "kind": sites.kind(url),
                        "count": 0,
                        "skus": [],
                    },
                )
                c["count"] += 1
                if sku not in c["skus"]:
                    c["skus"].append(sku)
        ordered = sorted(cited.values(), key=lambda c: (-c["count"], c["url"]))
        kinds = Counter[str]()
        for c in ordered:
            kinds[c["kind"]] += c["count"]
        return {
            "progress": _by_day(
                (v.asked_at, {"ours": 100.0 * v.names_us, "leader": 100.0 * v.names_leader})
                for v, _ in rows
            ),
            "engines": engines, "kinds": kinds.most_common(), "sources": ordered[:60],
            "prompts": [
                {"sku": sku, "engine": v.engine, "prompt": v.prompt, "kind": v.prompt_kind,
                 "answer": v.answer, "urls": v.cited_urls_json, "us": v.names_us,
                 "leader": v.names_leader}
                for v, sku in newest
            ],
        }  # fmt: skip

    @app.get("/api/assets")
    def assets() -> list[dict[str, Any]]:
        with db.session(engine) as s:
            last = {e.asset_id: e for e in s.scalars(
                select(db.JudgeEvaluation).order_by(db.JudgeEvaluation.id))}  # fmt: skip
            rows = s.execute(
                select(db.ContentAsset, db.Product.sku)
                .join(db.Product, db.Product.id == db.ContentAsset.product_id)
                .order_by(db.ContentAsset.id.desc())
            )
            return [_asset_row(a, sku, last[a.id]) for a, sku in rows]

    @app.get("/api/assets/{number}")
    def asset(number: int) -> dict[str, Any]:
        with db.session(engine) as s:
            a = s.get(db.ContentAsset, number)
            if not a:
                raise HTTPException(404, "There is no such draft.")
            product_row = s.get(db.Product, a.product_id)
            assert product_row is not None
            history = list(s.scalars(
                select(db.JudgeEvaluation).where(db.JudgeEvaluation.asset_id == number)
                .order_by(db.JudgeEvaluation.id.desc())
            ))  # fmt: skip
            snapshot = s.scalar(
                select(db.CompetitorSnapshot).where(
                    db.CompetitorSnapshot.product_id == a.product_id,
                    db.CompetitorSnapshot.program == a.program,
                ).order_by(db.CompetitorSnapshot.id.desc()).limit(1)
            )  # fmt: skip
            targets = s.scalars(
                select(db.SyndicationQueue).where(db.SyndicationQueue.asset_id == number)
            )
            return {
                **_asset_row(a, product_row.sku, history[0]), "product": product_row.name,
                "draft": a.draft_json, "markdown": a.body_markdown, "schema": a.schema_json_ld,
                "payload": a.payload_json, "strategy": a.strategy_json, "before": a.before_json,
                "budget": a.context_json.get("budget"),
                "images": a.attached_images_json, "videos": a.attached_videos_json,
                "advice": a.payload_json.get("advice", []),
                "missing": a.payload_json.get("missing", []),
                "simulated": bool(a.context_json["item"]["simulated"]),
                "snapshot": {"items": snapshot.items_json, "note": snapshot.note}
                if snapshot else None,
                "targets": [{"target": t.target, "status": t.status,
                             "folder": _short(settings, t.exported_to)}
                            for t in targets],
                "judgements": [
                    {"revision": e.revision, "model": e.judge_model, "overall": e.overall_score,
                     "impact": e.seo_aeo_geo_score, "conversion": e.conversion_score,
                     "authenticity": e.channel_authenticity_score,
                     "passed": e.compliance_passed, "flags": e.compliance_flags_json,
                     "rule_flags": e.rule_flags_json, "critique": e.critique,
                     "text": e.draft_markdown}
                    for e in history
                ],
            }  # fmt: skip

    @app.post("/api/assets/{number}/approve")
    def approve(number: int, body: Approve, request: Request) -> dict[str, bool]:
        queue.approve(engine, number, request.state.person, body.draft, body.reason)
        return {"ok": True}

    @app.post("/api/assets/{number}/reject")
    def reject(number: int, body: Note, request: Request) -> dict[str, bool]:
        queue.reject(engine, number, request.state.person, body.text)
        return {"ok": True}

    @app.post("/api/assets/{number}/regenerate")
    async def regenerate(number: int, body: Note, request: Request) -> dict[str, bool]:
        async with Http(settings.max_calls) as http:
            made = services.live(settings, http) if settings.live else demo.services(settings)
            await queue.regenerate(engine, made, number, request.state.person, body.text)
        return {"ok": True}

    @app.post("/api/assets/{number}/export")
    def export(number: int, request: Request) -> dict[str, str]:
        return {"folder": queue.export(engine, settings, number, request.state.person)}

    @app.post("/api/assets/{number}/push")
    async def push(number: int, request: Request) -> dict[str, Any]:
        return {"made": await queue.push(engine, settings, number, request.state.person)}

    @app.post("/api/assets/{number}/checked")
    def checked(number: int, request: Request) -> dict[str, bool]:
        queue.checked(engine, number, request.state.person)
        return {"ok": True}

    @app.post("/api/assets/{number}/posted")
    def posted(number: int, body: Note, request: Request) -> dict[str, bool]:
        queue.posted(engine, number, request.state.person, body.text.strip())
        return {"ok": True}

    @app.get("/api/log")
    def log() -> dict[str, Any]:
        with db.session(engine) as s:
            rows = s.scalars(select(db.AuditLog).order_by(db.AuditLog.id.desc()).limit(300))
            return {
                "intact": db.intact(s),
                "rows": [{"id": r.id, "at": r.at, "actor": r.actor, "event": r.event,
                          "detail": r.detail_json, "hash": r.hash[:12]} for r in rows],
            }  # fmt: skip

    @app.post("/api/run")
    async def run(body: Run, request: Request) -> dict[str, Any]:
        """Start one program, as its command line would. One at a time."""
        if body.program not in MODULES or set(body.options) - OPTIONS[body.program]:
            raise WorkError("There is no such program or option.")
        if running["busy"]:
            raise WorkError("Another run is still working. Try again when it ends.")
        command = [sys.executable, "-m", MODULES[body.program],
                   f"--mode={'live' if settings.live else 'dry-run'}"]  # fmt: skip
        command.append(f"--sku={body.sku}")
        # "--name=value" keeps a value from being read as another option.
        command += [f"--{k}={v}" for k, v in body.options.items() if v]
        running["busy"] = True
        try:
            with db.session(engine) as s:
                db.log(s, request.state.person, "run_started", program=body.program, sku=body.sku)
            done = await run_in_threadpool(
                subprocess.run, command, cwd=SUITE, capture_output=True, text=True, timeout=3600,
                encoding="utf-8", errors="replace", env={**os.environ, "PYTHONUTF8": "1"},
            )  # fmt: skip
        finally:
            running["busy"] = False
        text = (done.stdout + done.stderr).strip()[-3000:]
        return {"ok": done.returncode == 0, "output": text}

    @app.get("/feeds/{name}")
    def feed(name: str) -> Response:
        from prog1_ai_feed_publisher import publish

        with db.session(engine) as s:
            text = publish.files(s, settings.brand, f"https://{settings.domain}").get(name)
        if text is None:
            raise HTTPException(404, "There is no such feed.")
        kinds = {
            "xml": "application/xml",
            "csv": "text/csv",
            "html": "text/html",
            "jsonl": "application/jsonl",
            "md": "text/markdown",
            "txt": "text/plain",
        }
        return Response(text, media_type=f"{kinds[name.rsplit('.', 1)[1]]}; charset=utf-8")

    if DASHBOARD.is_dir():
        app.mount("/", StaticFiles(directory=DASHBOARD, html=True))
    else:

        @app.get("/")
        def not_built() -> PlainTextResponse:
            return PlainTextResponse(
                "The dashboard is not built. In the dashboard folder run: npm ci && npm run build"
            )

    return app


def main(argv: list[str] | None = None) -> int:
    import uvicorn

    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--mode", choices=("dry-run", "live"), default="dry-run")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8095)
    a = parser.parse_args(argv)
    cli.setup_log(False)
    try:
        settings = load(live=a.mode == "live")
        key = os.environ.get("GROWTH_REVIEW_KEY", "")
        if not key and a.host != "127.0.0.1":
            raise SettingsError("Set GROWTH_REVIEW_KEY before you open this to other computers.")
        if not key:
            key = secrets.token_urlsafe(12)
            print(f"Review key for this session: {key}")
        app = create_app(settings, key)
    except SettingsError as e:
        print(f"Stopped: {e}", file=sys.stderr)
        return 1
    print(f"Open http://{a.host}:{a.port} and sign in with your name and the review key.")
    uvicorn.run(app, host=a.host, port=a.port, log_level="warning")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
