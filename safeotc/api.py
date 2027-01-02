"""HTTP API for the member app, clinicians, admins and other agents.

SAFEOTC_ENV=dev python -m safeotc.api        # http://127.0.0.1:8000
"""

import hmac
import logging
import os
import time
from collections import defaultdict, deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import parse_qs

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from agents.runner import digest, load_skills
from evals.online import ReviewError
from evals.schema import Expect
from safeotc import a2a, login
from safeotc.config import ROOT, Settings
from safeotc.service import (
    CONSENT_VERSION,
    Checkout,
    Intake,
    RefusedError,
    Service,
    Session,
)
from src import basket, tracing
from src.catalog.store import DEFAULT_CATALOG_PATH
from src.safety.intake import describe
from src.safety.schemas import MemberProfile
from src.studio.editions import Audience
from src.supplements import finder, graph_rag, nutrition_rag, plans

logger = logging.getLogger("safeotc")
# Reachable without signing in. The A2A route checks its own key.
OPEN_PATHS = ("/healthz", "/login", "/a2a", "/.well-known/agent-card.json")
LOGIN_TRIES = 10  # per address, per minute
MAX_BODY = 64 * 1024
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; "
    "font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; "
    "form-action 'self'; frame-ancestors 'none'"
)


class Consent(BaseModel):
    accepted: Literal[True]
    version: str


class Cart(BaseModel):
    items: dict[str, int] = Field(max_length=40)


class ChatMessage(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


class SupplementQuestion(BaseModel):
    question: str = Field(min_length=2, max_length=300)
    about_me: str = Field(default="", max_length=500)


class Together(BaseModel):
    skus: list[str] = Field(min_length=1, max_length=20)
    about_me: str = Field(default="", max_length=500)


class Feedback(BaseModel):
    rating: int = Field(ge=1, le=5)
    comment: str = Field(default="", max_length=500)


class Decision(BaseModel):
    role: Literal["MD", "AME"]
    approve: bool
    reviewer: str = Field(min_length=2, max_length=60)
    note: str = Field(default="", max_length=200)


class Choice(BaseModel):
    kind: Literal["swap", "remove", "clinician"]


class KitRequest(BaseModel):
    items: list[Annotated[str, Field(pattern=r"^\d{4}$")]] = Field(min_length=1, max_length=20)
    demo_data: bool = False


class EditionDecision(BaseModel):
    release: bool = False  # the safe default: hold it back
    reviewer: str = Field(min_length=2, max_length=60)
    note: str = Field(default="", max_length=200)


class Ruling(BaseModel):
    """A person's ruling on a run that an evaluator failed."""

    real: bool
    reviewer: str = Field(min_length=2, max_length=60)
    note: str = Field(default="", max_length=300)
    expect: Expect | None = None  # with a real failure, this makes a test case
    text: str = Field(default="", max_length=1000)
    no_personal_details: bool = False


def _about(profile: MemberProfile, said: str) -> str:
    """What the person typed now, with what the session already knows."""
    return ". ".join(x for x in (said, describe(profile)) if x)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    service = Service(settings)
    load_skills()  # refuse to start if a skill file changed since it was reviewed
    docs = "/api/docs" if settings.dev else None

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        service.evals.start()
        yield
        service.evals.stop()

    app = FastAPI(
        title="SafeOTC",
        lifespan=lifespan,
        docs_url=docs,
        redoc_url=None,
        openapi_url="/api/openapi.json" if docs else None,
    )
    app.state.service = service
    hits: dict[str, deque[float]] = defaultdict(deque)

    @app.middleware("http")
    async def protect(request: Request, call_next: Any) -> Response:
        if int(request.headers.get("content-length") or 0) > MAX_BODY:
            return JSONResponse({"detail": "Request is too large."}, 413)
        signing_in = request.url.path == "/login"
        if signing_in or request.url.path.startswith(("/api", "/a2a")):
            key, moment = request.client.host if request.client else "?", time.monotonic()
            recent = hits[f"login {key}" if signing_in else key]
            while recent and recent[0] < moment - 60:
                recent.popleft()
            if len(recent) >= (LOGIN_TRIES if signing_in else settings.rate_per_minute):
                return JSONResponse(
                    {"detail": "Too many requests. Wait a minute."}, 429, {"Retry-After": "60"}
                )
            recent.append(moment)
            if len(hits) > 10_000:
                hits.clear()
        signed_in = login.cookie_ok(service.crypto, request.cookies.get(login.COOKIE, ""))
        response: Response
        if not settings.login_user or signed_in or request.url.path in OPEN_PATHS:
            response = await call_next(request)
        elif request.url.path == "/":
            response = RedirectResponse("/login", 303)
        else:
            response = JSONResponse({"detail": "Sign in first."}, 401)
        response.headers.update(
            {
                "Content-Security-Policy": CSP,
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
                "Strict-Transport-Security": "max-age=63072000; includeSubDomains",
            }
        )
        if request.url.path.startswith(("/api", "/files", "/a2a")):
            response.headers["Cache-Control"] = "no-store"
        return response

    if settings.cors:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(settings.cors),
            allow_methods=["GET", "POST", "PUT"],
            allow_headers=["Authorization", "Content-Type"],
        )

    @app.exception_handler(RefusedError)
    async def refused(_: Request, e: RefusedError) -> JSONResponse:
        return JSONResponse({"detail": str(e)}, e.status)

    def bearer(authorization: Annotated[str, Header()] = "") -> str:
        return authorization.removeprefix("Bearer ").strip()

    def member(token: Annotated[str, Depends(bearer)]) -> Session:
        return service.load(token)

    def key_check(expected: str, given: str) -> None:
        if not expected or not hmac.compare_digest(expected.encode(), given.encode()):
            raise HTTPException(401, "A valid key is required.")

    def admin(x_admin_key: Annotated[str, Header()] = "") -> None:
        key_check(settings.admin_key, x_admin_key)

    def reviewer(x_reviewer_key: Annotated[str, Header()] = "") -> None:
        key_check(settings.reviewer_key, x_reviewer_key)

    Member = Annotated[Session, Depends(member)]  # noqa: N806  (to read a session)
    Token = Annotated[str, Depends(bearer)]  # noqa: N806  (to change one: `with service.session`)

    def view(session: Session) -> dict[str, Any]:
        profile = session.sales.profile
        return {
            "id": session.id,
            "trace_id": session.trace_id,
            "intake": session.intake.model_dump(),
            "missing": session.intake.missing,
            "allergies": [*(profile.allergies or []), *profile.allergy_classes],
            "medications": [*(profile.medications or []), *profile.unrecognized_medications],
            "unchecked": profile.unrecognized_medications,
            "cart": session.sales.cart,
            "messages": [m.model_dump(mode="json") for m in session.sales.messages],
            "order": session.order,
            "card": service.card_links(session),
            "critic": session.critic,
            "simulation": settings.simulate,
        }

    def checked(session: Session, report: Any) -> dict[str, Any]:
        return {
            "report": service.readable(session.id, report.model_dump()),
            "reviewed": service.fingerprint(session, report),
            "quote": service.quote(session),
            "approval": service.approval(session, report),
            "options": service.options(session, report),
            "cart": [
                {
                    **service.product_view(session, p),
                    "quantity": q,
                    "swaps": service.swaps(session, p),
                }
                for n, q in session.sales.cart.items()
                if (p := service.catalog.get(n))
            ],
        }

    @app.get("/login")
    def login_page() -> HTMLResponse:
        return HTMLResponse(login.page())

    @app.post("/login")
    async def sign_in(request: Request) -> Response:
        form = parse_qs((await request.body()).decode("utf-8", "replace"))
        user, password = (form.get(k, [""])[0] for k in ("user", "password"))
        # Check both, so the time taken doesn't reveal which one was wrong.
        known = hmac.compare_digest(user.encode(), settings.login_user.encode())
        right = bool(settings.login_hash) and login.password_ok(password, settings.login_hash)
        ok = bool(settings.login_user) and known and right
        service.store.audit(
            session_id="site", trace_id=digest(str(time.time_ns()))[:32], actor="site",
            event="sign_in", verdict="PASS" if ok else "BLOCK",
        )  # fmt: skip
        if not ok:
            return HTMLResponse(login.page(failed=True), 401)
        response = RedirectResponse("/", 303)
        response.set_cookie(
            login.COOKIE, login.make_cookie(service.crypto), max_age=login.HOURS * 3600,
            httponly=True, samesite="strict", secure=settings.public_url.startswith("https"),
        )  # fmt: skip
        return response

    @app.get("/healthz")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/about")
    def about() -> dict[str, Any]:
        d = service.catalog.data
        return {
            "consent_version": CONSENT_VERSION,
            "simulation": settings.simulate,
            "products": len(d.products),
            "categories": service.catalog.categories,
            "sources": sorted(
                {s for k in load_skills().values() for s in k.sources.split("; ") if ".pdf" in s}
            ),
            "skills": [
                {"name": s.name, "description": s.description, "version": s.version, "gate": s.gate,
                 "inputs": s.inputs, "sources": s.sources, "sha256": s.sha256}
                for s in load_skills().values()
            ],
        }  # fmt: skip

    @app.post("/api/session")
    def start(consent: Consent) -> dict[str, Any]:
        session, token = service.start(consent.version)
        return {"token": token, "session": view(session)}

    @app.get("/api/session")
    def current(session: Member) -> dict[str, Any]:
        return view(session)

    @app.put("/api/session/intake")
    def intake(body: Intake, token: Token) -> dict[str, Any]:
        with service.session(token) as session:
            run = service.set_intake(session, body)
        return {"session": view(session), "screening": run.result.model_dump()}

    @app.get("/api/ingredients")
    def ingredients(session: Member, q: str = "") -> list[dict[str, Any]]:
        q = q.strip().lower()[:40]
        if len(q) < 2:
            return []
        registry = service.registry
        known = [
            {"name": i.name, "unii": i.unii, "also": [a for a in i.aliases if q in a]}
            for i in registry.ingredients.values()
            if q in i.name or any(q in a for a in i.aliases)
        ]
        names = {k["name"] for k in known}
        listed = [
            {"name": e["name"], "unii": (e["unii"] or [None])[0], "also": []}
            for e in registry.fda.values()
            if q in e["name"] and not any(e["name"].startswith(n) for n in names)
        ]
        return sorted(known + listed, key=lambda r: not r["name"].startswith(q))[:12]

    @app.get("/api/recommendations")
    def recommendations(
        session: Member,
        q: Annotated[str, Field(max_length=300)] = "",
        max_price: float | None = None,
    ) -> list[dict[str, Any]]:
        return service.recommend(session, q or session.intake.problem, max_price)

    @app.post("/api/supplements/find")
    def supplements(body: SupplementQuestion, session: Member) -> finder.Finding:
        """Supplements for a need. The medicines and allergies already given are checked too."""
        return finder.find(body.question, _about(session.sales.profile, body.about_me))

    @app.post("/api/supplements/graph")
    def graph(body: SupplementQuestion, session: Member) -> graph_rag.Answer:
        """An answer with its evidence: the links walked, quoted studies and what was held back."""
        return graph_rag.ask(body.question, _about(session.sales.profile, body.about_me))

    @app.post("/api/supplements/nutrition")
    def nutrition(body: SupplementQuestion, session: Member) -> nutrition_rag.BookAnswer:
        """An answer from the nutrition textbook, with the page of every quote."""
        return nutrition_rag.ask(body.question, _about(session.sales.profile, body.about_me))

    @app.post("/api/supplements/plan")
    def plan(body: plans.PlanRequest, session: Member) -> plans.Plan:
        """A food-first nutrition plan for an adult. The session's medicines are checked too."""
        about = _about(session.sales.profile, body.about_me)[:500]
        return plans.make(body.model_copy(update={"about_me": about}))

    @app.post("/api/supplements/together")
    def together(body: Together, session: Member) -> basket.Basket:
        """Check products together, along with the member's cart, medicines and allergies."""
        try:
            about = _about(session.sales.profile, body.about_me)
            return basket.check([*session.sales.cart, *body.skus], about)
        except KeyError as e:
            raise HTTPException(404, f"Not in our lists: {e.args[0]}") from None

    @app.put("/api/session/cart")
    def cart(body: Cart, token: Token) -> dict[str, Any]:
        with service.session(token) as session:
            report = service.set_cart(session, body.items)
        return checked(session, report)

    @app.get("/api/session/check")
    def check(session: Member) -> dict[str, Any]:
        return checked(session, service.check(session))

    @app.get("/api/session/starter")
    def starter(session: Member) -> list[dict[str, Any]]:
        return service.starter(session)

    @app.post("/api/session/choice")
    def choice(body: Choice, token: Token) -> dict[str, Any]:
        with service.session(token) as session:
            report = service.choose(session, body.kind)
        return checked(session, report)

    @app.post("/api/session/approval")
    def request_approval(token: Token) -> dict[str, Any]:
        with service.session(token) as session:
            body = service.request_approval(session)
        return service.approval_view(body["id"])

    @app.get("/api/session/approval")
    def approval(session: Member) -> dict[str, Any]:
        if not session.approval_id:
            raise HTTPException(404, "No approval was requested.")
        return service.approval_view(session.approval_id)

    @app.post("/api/review/{approval_id}", dependencies=[Depends(reviewer)])
    def review(approval_id: str, body: Decision) -> dict[str, Any]:
        service.decide(approval_id, body.role, body.approve, body.reviewer, False, body.note)
        return service.approval_view(approval_id)

    @app.get("/api/review", dependencies=[Depends(reviewer)])
    def queue() -> list[dict[str, Any]]:
        rows = service.store.rows("SELECT id FROM approvals WHERE status = 'PENDING'")
        return [service.approval_view(r["id"]) for r in rows]

    @app.post("/api/simulate/clinician")
    def simulate(body: Decision, session: Member) -> dict[str, Any]:
        """Stands in for a clinician in a demo. Off unless simulation is on."""
        if not settings.simulate:
            raise HTTPException(404)
        if not session.approval_id:
            raise HTTPException(404, "No approval was requested.")
        service.decide(
            session.approval_id, body.role, body.approve, "Simulated clinician", True, body.note
        )
        return service.approval_view(session.approval_id)

    @app.post("/api/payment-token/{kind}")
    def payment_token(kind: Literal["flex", "card"], token: Token) -> dict[str, str]:
        with service.session(token) as session:
            return service.payment_token(session, kind)

    @app.post("/api/session/checkout")
    def checkout(body: Checkout, token: Token) -> dict[str, Any]:
        with service.session(token) as session:
            service.checkout(session, body)
        return view(session)

    @app.post("/api/session/chat")
    def chat(body: ChatMessage, token: Token) -> dict[str, Any]:
        with service.session(token) as session:
            answer = service.chat(session, body.text)
        return {"answer": answer, "session": view(session)}

    @app.post("/api/session/feedback")
    def feedback(body: Feedback, session: Member) -> dict[str, Any]:
        return service.review(session, body.rating, body.comment)

    @app.get("/api/session/trace")
    def trace(session: Member) -> dict[str, Any]:
        return {
            "events": service.store.events(session.id),
            "audit": service.store.verify_audit(),
            "sent_to_agents": service.context(session).model_dump(),
        }

    @app.get("/api/admin/dashboard", dependencies=[Depends(admin)])
    def dashboard() -> dict[str, Any]:
        return service.dashboard()

    @app.get("/api/admin/evaluation", dependencies=[Depends(admin)])
    def evaluation() -> dict[str, Any]:
        return service.evals.summary()

    @app.get("/api/admin/evaluation/tests", dependencies=[Depends(admin)])
    def evaluation_tests() -> list[dict[str, Any]]:
        return service.evals.test_cases()

    @app.get("/api/admin/evaluation/{trace_id}", dependencies=[Depends(admin)])
    def evaluation_detail(trace_id: str) -> dict[str, Any]:
        found = service.evals.detail(trace_id)
        if found is None:
            raise HTTPException(404, "That run was not found, or its content was deleted.")
        # A trace can hold health details, so each look at one is on the record.
        service.store.audit(
            session_id=found["trace"]["session_id"], trace_id=trace_id, actor="human:staff",
            event="trace_viewed",
        )  # fmt: skip
        return found

    @app.post("/api/admin/evaluation/{trace_id}", dependencies=[Depends(admin)])
    def evaluation_ruling(trace_id: str, body: Ruling) -> dict[str, Any]:
        try:
            case = service.evals.decide(trace_id, **dict(body))
        except ReviewError as e:
            raise HTTPException(409, str(e)) from None
        service.store.audit(
            session_id="site", trace_id=trace_id, actor="human:staff", event="run_reviewed",
            verdict="REAL" if body.real else "NOT_A_PROBLEM",
            detail={"reviewer": body.reviewer, "test_case": case.id if case else ""},
        )  # fmt: skip
        return {"test_case": case.model_dump(exclude_unset=True) if case else None}

    @app.get("/api/studio", dependencies=[Depends(admin)])
    def studio() -> dict[str, Any]:
        return service.studio_options()

    @app.post("/api/studio/editions", dependencies=[Depends(admin)])
    def edition(body: Audience) -> dict[str, Any]:
        return service.make_edition(body)

    @app.post("/api/studio/kits", dependencies=[Depends(admin)])
    def commerce_kit(body: KitRequest) -> dict[str, Any]:
        return service.make_kit(body.items, body.demo_data)

    @app.post("/api/studio/editions/{edition_id}/decision", dependencies=[Depends(admin)])
    def edition_decision(edition_id: str, body: EditionDecision) -> dict[str, str]:
        return service.decide_edition(edition_id, body.release, body.reviewer, body.note)

    @app.get("/api/admin/events", dependencies=[Depends(admin)])
    def events(session_id: str | None = None) -> list[dict[str, Any]]:
        return service.store.events(session_id, 200)

    @app.get("/files/{name}")
    def file(name: str, expires: int, signature: str) -> Response:
        if not service.crypto.link_ok(name, expires, signature):
            raise HTTPException(403, "This link has expired.")
        try:
            data = service.objects.read(name)
        except FileNotFoundError:
            raise HTTPException(404) from None
        kinds = {"png": "image/png", "pdf": "application/pdf", "zip": "application/zip"}
        return Response(data, media_type=kinds[name.rpartition(".")[2]])

    @app.get("/.well-known/agent-card.json")
    def card() -> dict[str, Any]:
        return a2a.agent_card(settings.public_url)

    @app.post("/a2a")
    def agent(body: dict[str, Any], x_a2a_key: Annotated[str, Header()] = "") -> dict[str, Any]:
        key_check(settings.a2a_key, x_a2a_key)
        trace_id = digest(str(time.time_ns()))[:32]

        def emit(**event: Any) -> None:
            service.store.audit(session_id="a2a", trace_id=trace_id, **event)

        with tracing.run("a2a", session_id="a2a", sink=service.evals.record) as root:
            answer = a2a.handle(body, emit)
            root.output = {"answered": "result" in answer}
        return answer

    app.mount(
        "/product-images", StaticFiles(directory=DEFAULT_CATALOG_PATH.parent / "images"), "images"
    )
    dist = Path(os.environ.get("SAFEOTC_FRONTEND", ROOT / "frontend" / "build"))
    if (dist / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), "assets")

        @app.get("/")
        def home() -> FileResponse:
            return FileResponse(dist / "index.html", headers={"Cache-Control": "no-cache"})

    return app


def main() -> None:
    import uvicorn

    logging.basicConfig(level=logging.INFO)
    uvicorn.run(
        create_app(),
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "8000")),
        server_header=False,
        access_log=False,  # requests are on the audit trail, without query strings or addresses
    )


if __name__ == "__main__":
    main()
