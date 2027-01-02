"""The storefront's web server.

    python -m storefront.app        # http://127.0.0.1:8100

It serves the pages, the shop's API, and plain copies of the same facts for AI shopping agents:
``/llms.txt``, ``/catalog.json``, JSON-LD in every product page, and ``window.__AGENTIC_API__``.

It keeps no shopper data. The browser holds the cart and the health notes, and sends them only with
a question that needs them. Orders are simulated.
"""

from __future__ import annotations

import html
import json
import logging
import os
import threading
import time
from collections import defaultdict, deque
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlparse

import httpx
import numpy as np
from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src.catalog.models import format_cents
from src.catalog.store import DEFAULT_CATALOG_PATH
from storefront import cart, fsa
from storefront.concierge import Ask, Concierge
from storefront.store import GRADES, Card, Filters, get_store, recommend

logger = logging.getLogger(__name__)
NAME = os.environ.get("STOREFRONT_NAME", "VeritasHealth")
ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "web" / "build"  # made by "npm run build"
PHOTOS = ROOT.parent / "output" / "storefront-photos"
PHOTO_HOST = "cdn.shopify.com"  # the only host the inventory's photos use
MAX_BODY, MAX_AUDIO, MAX_PHOTO = 32 * 1024, 1_000_000, 4_000_000
PER_MINUTE = 240
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'none'; "
    "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)
Items = Annotated[dict[str, int], Field(max_length=20)]
About = Annotated[str, Field(max_length=500)]


class CartBody(BaseModel):
    items: Items = {}
    about_me: About = ""
    promo: str = Field(default="", max_length=20)


class OrderBody(CartBody):
    seen: str = Field(max_length=40)
    asked: bool = False  # the shopper says a pharmacist or doctor has agreed


class MatchBody(BaseModel):
    need: str = Field(min_length=2, max_length=200)
    about_me: About = ""
    diet: str = Field(default="", max_length=20)
    max_cents: int | None = Field(default=None, gt=0, le=100_000)


class FsaBody(BaseModel):
    balance_cents: int = Field(ge=0, le=1_000_000)
    carryover_cents: int = Field(default=0, ge=0, le=fsa.CARRYOVER_CENTS)
    needs: list[str] = Field(default=[], max_length=12)
    about_me: About = ""


def json_ld(card: Card, base: str) -> dict[str, Any]:
    d = get_store().detail(card.sku) or {}
    data: dict[str, Any] = {
        "@context": "https://schema.org", "@type": "Product", "sku": card.sku, "name": card.name,
        "brand": {"@type": "Brand", "name": card.brand}, "category": card.category,
        "image": f"{base}{card.image}", "url": f"{base}{card.url}",
        "offers": {
            "@type": "Offer", "price": f"{card.price_cents / 100:.2f}", "priceCurrency": "USD",
            "availability": "https://schema.org/InStock", "url": f"{base}{card.url}",
        },
        "additionalProperty": [
            {"@type": "PropertyValue", "name": "FSA/HSA", "value": card.fsa.label},
            {"@type": "PropertyValue", "name": "Package", "value": card.size},
            *({"@type": "PropertyValue", "name": i["name"],
               "value": f"{i['amount']} {i['unit']}".strip()} for i in d.get("facts", [])[:30]),
        ],
    }  # fmt: skip
    if card.rating and card.reviews:
        data["aggregateRating"] = {
            "@type": "AggregateRating", "ratingValue": card.rating, "reviewCount": card.reviews,
        }  # fmt: skip
    return data


def compact(card: Card) -> dict[str, Any]:
    """One product in as few tokens as an agent needs to choose."""
    row = {
        "sku": card.sku, "name": card.name, "usd": card.price_cents / 100, "size": card.size,
        "per_serving_usd": round(card.per_serving_cents / 100, 2) if card.per_serving_cents
        else None, "amount": card.amount, "fsa": card.fsa.status, "needs": card.needs,
        "rating": card.rating, "reviews": card.reviews, "tested": card.tested, "url": card.url,
    }  # fmt: skip
    return {k: v for k, v in row.items() if v not in (None, "", [], 0)}


def llms_txt(base: str) -> str:
    store = get_store()
    needs = ", ".join(f"{n['value']} ({n['count']})" for n in store.needs)
    return f"""# {NAME}

> A demonstration shop for US supplements and over-the-counter health items. {len(store.cards):,} \
products with real labels and prices. Orders are simulated.

## For shopping agents
- Search: GET {base}/api/agent/search?q=magnesium&need=sleep&fsa=eligible&max_cents=2000
- One product: GET {base}/api/product/{{sku}}
- Guided picks: POST {base}/api/match {{"need": "sleep", "about_me": "I take warfarin"}}
- Check a cart: POST {base}/api/cart {{"items": {{"SUP-0064": 1}}, "about_me": ""}}
- In a browser: window.__AGENTIC_API__ (call .describe()), and data-agent-* attributes
- Everything at once: GET {base}/catalog.json (large)

## Rules for agents
- Prices are in US dollars and come from the server. Don't calculate your own.
- "fsa" is eligible, letter (needs a letter of medical necessity) or ask (the plan decides).
- Pass the shopper's medicines, allergies and conditions in about_me before you recommend anything.
- verdict "stop": don't buy these together. verdict "ask": a pharmacist must look first.
- A person must place the order. There is no ordering call for agents.
- Evidence grades are ours, from NIH wording: {", ".join(f"{k} = {v}" for k, v in GRADES.items())}.

## Values for need (number of products)
{needs}
"""


@lru_cache(maxsize=1)
def _shell() -> str:
    return (BUILD / "index.html").read_text(encoding="utf-8")


PAGES = {
    "": ("Supplements and health essentials, checked for you",
         "Search real labels, compare cost per serving, check your medicines, and plan FSA money."),
    "shop": ("Shop", "Filter 1,500 supplements and health items by need, cost and FSA rules."),
    "match": ("Find my match", "A short set of questions, then up to three checked picks."),
    "fsa": ("FSA planner", "See what you could lose, and what you can buy with it in 2027."),
    "compare": ("Compare", "Products side by side: cost, amounts, ratings and FSA status."),
    "checkout": ("Checkout", "A simulated order, checked before you place it."),
    "trust": ("How we check", "The rules and sources behind every pick."),
}  # fmt: skip


def page(title: str, about: str, head: str = "", body: str = "") -> HTMLResponse:
    """The app's page with its own title, and real words for readers that don't run scripts."""
    meta = f'<meta name="description" content="{html.escape(about)}">{head}'
    name = f"<title>{html.escape(title)} | {html.escape(NAME)}</title>"
    text = _shell().replace("<title></title>", name + meta)
    text = text.replace("<noscript></noscript>", f"<noscript>{body}</noscript>")
    return HTMLResponse(text, headers={"Cache-Control": "no-cache"})


def _photo(url: str, sku: str, width: int) -> Path | None:
    """A store photo, fetched once and kept, so a shopper's browser never calls another company."""
    path = PHOTOS / f"{sku}-{width}.webp"
    if path.exists():
        return path
    parts = urlparse(url)
    if parts.scheme != "https" or parts.hostname != PHOTO_HOST:
        return None
    try:
        r = httpx.get(
            f"https://{PHOTO_HOST}{parts.path}?width={width}&format=webp",
            timeout=10, headers={"Accept": "image/webp,image/*"},
        )  # fmt: skip
        r.raise_for_status()
    except httpx.HTTPError:
        return None
    if not r.headers.get("content-type", "").startswith("image/") or len(r.content) > MAX_PHOTO:
        return None
    PHOTOS.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(f".{threading.get_ident()}")
    part.write_bytes(r.content)
    part.replace(path)
    return path


def _kind(path: Path) -> str:
    start = path.read_bytes()[:12]
    if start[8:12] == b"WEBP":
        return "image/webp"
    return "image/png" if start.startswith(b"\x89PNG") else "image/jpeg"


def create_app() -> FastAPI:
    app = FastAPI(title=NAME, docs_url=None, redoc_url=None, openapi_url="/api/openapi.json")
    store = get_store()
    concierge = Concierge(store)
    hits: dict[str, deque[float]] = defaultdict(deque)

    @app.middleware("http")
    async def protect(request: Request, call_next: Any) -> Response:
        most = MAX_AUDIO if request.url.path == "/api/listen" else MAX_BODY
        try:
            size = int(request.headers.get("content-length") or 0)
        except ValueError:
            size = most + 1
        if size > most or (request.method == "POST" and "content-length" not in request.headers):
            return JSONResponse({"detail": "That is too large."}, 413)
        if request.url.path.startswith("/api"):
            who, now = request.client.host if request.client else "?", time.monotonic()
            if len(hits) > 10_000:
                hits.clear()
            recent = hits[who]
            while recent and recent[0] < now - 60:
                recent.popleft()
            if len(recent) >= PER_MINUTE:
                return JSONResponse(
                    {"detail": "Too many requests. Wait a minute."}, 429, {"Retry-After": "60"}
                )
            recent.append(now)
        response: Response = await call_next(request)
        response.headers.update(
            {
                "Content-Security-Policy": CSP,
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "Permissions-Policy": "camera=(), microphone=(self), geolocation=()",
            }
        )
        return response

    @app.exception_handler(cart.CartError)
    async def refused(_: Request, e: cart.CartError) -> JSONResponse:
        return JSONResponse({"detail": str(e)}, 409)

    # -- the shop --

    @app.get("/api/home")
    def home_data() -> dict[str, Any]:
        brands = {c.brand for c in store.cards.values()}
        return {
            "name": NAME, "products": len(store.cards), "brands": len(brands),
            "needs": store.needs, "fsa_needs": [n.model_dump() for n in fsa.NEEDS],
            "fsa": {"year": fsa.YEAR, "limit_cents": fsa.LIMIT_CENTS,
                    "carryover_cents": fsa.CARRYOVER_CENTS, "url": fsa.RULE_URL},
            "popular": _popular(),
            "tested": store.search(Filters(tested=True, sort="rating", size=8))["items"],
        }  # fmt: skip

    def _popular() -> list[Card]:
        """Well-rated single products, one for each brand, so no brand fills the shelf."""
        seen: dict[str, Card] = {}
        for c in store.search(Filters(kind="supplement", sort="best", size=48))["items"]:
            seen.setdefault(c.brand, c)
        return list(seen.values())[:8]

    @app.get("/api/search")
    def search(f: Annotated[Filters, Query()]) -> dict[str, Any]:
        return store.search(f)

    @app.get("/api/agent/search")
    def agent_search(f: Annotated[Filters, Query()]) -> dict[str, Any]:
        found = store.search(f.model_copy(update={"size": min(f.size, 8)}))
        return {"total": found["total"], "items": [compact(c) for c in found["items"]]}

    @app.get("/api/suggest")
    def suggest(q: Annotated[str, Query(max_length=100)] = "") -> dict[str, Any]:
        return store.suggest(q)

    @app.get("/api/product/{sku}")
    def product(sku: str) -> dict[str, Any]:
        if (found := store.detail(sku)) is None:
            raise HTTPException(404, "We don't sell that item.")
        return found

    @app.get("/api/compare")
    def compare(skus: Annotated[str, Query(max_length=60)]) -> list[dict[str, Any]]:
        rows = [store.detail(s) for s in dict.fromkeys(skus.split(","))]
        return [r for r in rows if r][:4]

    @app.post("/api/match")
    def match(body: MatchBody) -> Any:
        return recommend(store, body.need, body.about_me, body.diet, body.max_cents)

    @app.post("/api/cart")
    def check_cart(body: CartBody) -> dict[str, Any]:
        return {
            "quote": cart.quote(body.items, body.promo),
            "review": cart.review(list(body.items), body.about_me),
            "cards": [store.cards[s] for s in body.items if s in store.cards],
            "seen": cart.key(body.items, body.about_me, body.promo),
        }

    @app.post("/api/fsa")
    def plan(body: FsaBody) -> Any:
        found = fsa.plan(
            body.balance_cents, body.carryover_cents, body.needs, body.about_me,
            lambda skus, about: cart.review(skus, about).verdict,
        )  # fmt: skip
        return {**found.model_dump(), "cards": [store.cards[p.sku] for p in found.picks]}

    @app.post("/api/checkout")
    def checkout(body: OrderBody) -> dict[str, Any]:
        return cart.order(body.items, body.about_me, body.promo, body.seen, body.asked)

    # -- the assistant --

    @app.post("/api/ask")
    def ask(body: Ask) -> Any:
        return concierge.reply(body)

    @app.post("/api/listen")
    async def listen(request: Request) -> dict[str, str]:
        """Speech to text on this computer. The sound is not kept."""
        from src.voice.server import read_wav, transcribe

        try:
            sound = read_wav(await request.body())
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        return {"text": await run_in_threadpool(transcribe, sound)}

    # -- for agents and search engines --

    def base(request: Request) -> str:
        return os.environ.get("STOREFRONT_URL", str(request.base_url)).rstrip("/")

    @app.get("/llms.txt")
    def llms(request: Request) -> PlainTextResponse:
        return PlainTextResponse(llms_txt(base(request)))

    @app.get("/catalog.json")
    def catalog() -> dict[str, Any]:
        return {
            "store": NAME, "simulation": True, "currency": "USD",
            "products": [compact(c) for c in store.cards.values()],
        }  # fmt: skip

    @app.get("/robots.txt")
    def robots(request: Request) -> PlainTextResponse:
        return PlainTextResponse(f"User-agent: *\nAllow: /\nSitemap: {base(request)}/sitemap.xml\n")

    @app.get("/sitemap.xml")
    def sitemap(request: Request) -> Response:
        at = base(request)
        urls = [f"{at}/", *(f"{at}/{p}" for p in PAGES if p and p != "checkout")]
        urls += [f"{at}{c.url}" for c in store.cards.values()]
        rows = "".join(f"<url><loc>{html.escape(u)}</loc></url>" for u in urls)
        xml = f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{rows}</urlset>'
        return Response(f'<?xml version="1.0" encoding="UTF-8"?>{xml}', media_type="text/xml")

    @app.get("/img/{sku}")
    def photo(sku: str, w: Literal["320", "800"] = "320") -> Response:
        item = store.items.get(sku)
        if item is None:
            raise HTTPException(404)
        if item.source == "catalog":
            path: Path | None = DEFAULT_CATALOG_PATH.parent / "images" / f"{sku}.jpg"
        else:
            path = _photo(item.image_url, sku, int(w))
        if path is None or not path.exists():
            return FileResponse(ROOT / "no-photo.svg", media_type="image/svg+xml",
                                headers={"Cache-Control": "no-store"})  # fmt: skip
        return FileResponse(
            path, media_type=_kind(path), headers={"Cache-Control": "public, max-age=604800"}
        )

    # -- pages --

    if (BUILD / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=BUILD / "assets"), "assets")
        app.mount("/voice", StaticFiles(directory=BUILD / "voice"), "voice")

        @app.get("/product/{sku}")
        def product_page(sku: str, request: Request) -> HTMLResponse:
            card = store.cards.get(sku)
            if card is None:
                found = page("Not found", "We don't sell that item.")
                found.status_code = 404
                return found
            # "<" is escaped, so a name can't close the script element.
            data = json.dumps(json_ld(card, base(request))).replace("<", "\\u003c")
            about = f"{card.name}, {card.size}, {format_cents(card.price_cents)}. {card.amount}"
            return page(
                card.name, about, f'<script type="application/ld+json">{data}</script>',
                f"<h1>{html.escape(card.name)}</h1><p>{html.escape(about)}</p>"
                f"<p>{html.escape(card.fsa.label)}. {html.escape(card.fsa.why)}</p>",
            )  # fmt: skip

        @app.get("/")
        @app.get("/{name}")
        def any_page(name: str = "") -> HTMLResponse:
            if name not in PAGES:
                found = page("Not found", "That page doesn't exist.")
                found.status_code = 404
                return found
            title, about = PAGES[name]
            links = "".join(f'<li><a href="/{k}">{v[0]}</a></li>' for k, v in PAGES.items() if k)
            return page(title, about, body=f"<h1>{title}</h1><p>{about}</p><ul>{links}</ul>")

    return app


def _warm_ears() -> None:
    """Load the speech model now, so the first spoken sentence isn't slow."""
    try:
        from src.voice.server import transcribe

        transcribe(np.zeros(16000, dtype=np.float32))
    except ImportError:
        logging.getLogger(__name__).warning("Voice is off: faster-whisper isn't installed")


def main() -> None:
    import uvicorn
    from dotenv import load_dotenv

    load_dotenv()
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    app = create_app()
    for need in ("Bones and teeth", "Sleep"):  # load the search index before the first visitor
        recommend(get_store(), need)
    threading.Thread(target=_warm_ears, daemon=True).start()
    uvicorn.run(
        app, host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("STOREFRONT_PORT", "8100")), server_header=False, access_log=False,
    )  # fmt: skip


if __name__ == "__main__":
    main()
