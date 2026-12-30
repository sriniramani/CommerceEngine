"""The orchestrator: one member session from consent to order, with every step on the audit trail.

Models never decide anything here. Checks are skills run by ``agents.runner``; the clinician gate,
payment simulation and creative studio follow from their results.
"""

from __future__ import annotations

import json
import re
import secrets
import sqlite3
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, timedelta
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from agents.contracts import AgeGroup, CheckContext, CheckReport, PlanName, SkillRun
from agents.runner import digest, run_checks, run_skill
from evals.online import Evaluator
from evals.store import EvalStore
from safeotc.approvals import build_bundle, reasons
from safeotc.card_image import draw_card
from safeotc.config import Settings
from safeotc.crypto import Crypto
from safeotc.objects import open_store
from safeotc.store import Store, now
from src import tracing
from src.catalog.models import Product, format_cents
from src.catalog.store import MAX_QUANTITY, SearchFilters, get_catalog, mentions_child, quarter_end
from src.publisher import pipeline as publisher
from src.publisher.items import UnknownItemError
from src.safety import california, faa, guard, qa
from src.safety.insurance import aetna_rules
from src.safety.intake import ALLERGENS, read_profile
from src.safety.registry import get_registry
from src.sales.agent import PILOT_OFF, Message, SalesAgent, SalesSession
from src.sales.grounding import price_errors
from src.sales.understanding import understand
from src.security.pii_redactor import redact_pii
from src.studio import editions
from src.studio.care_card import card_pdf, create_card
from src.studio.renderer import data_uri, relative_path

CONSENT_VERSION = "2026-01"
CONFIRM = "COMPLETE TRANSACTION"
HELD_REPLY = (
    "I found a mistake in my answer, so I held it back. Please use the product list, where every "
    "price comes straight from the booklet."
)
CONDITIONS = ("kidney disease", "liver disease", "high blood pressure", "bleeding disorder")
PILOT_STAYS_ON = (
    "You answered that you fly, so the pilot checks stay on. To change that, edit your answers."
)
# "Fresno CA", "Fresno, California 93721", or a ZIP code from 90000 to 96199, at the end.
CALIFORNIA_ADDRESS = re.compile(
    r"\b(?:CA|California)\b[\s,]*(?:\d{5}(?:-\d{4})?)?\s*$|\b9(?:[0-5]\d{3}|6[01]\d{2})(?:-\d{4})?\s*$"
)


class RefusedError(Exception):
    """A request the rules don't allow. The message is shown to the member."""

    refusal = True  # tracing records it as the rules working, not as a fault

    def __init__(self, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.status = status


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Intake(Strict):
    age_group: AgeGroup | None = None
    pregnant: bool = False
    conditions: list[Literal[CONDITIONS]] = Field(default_factory=list)  # type: ignore[valid-type]
    allergies: list[str] | None = Field(default=None, max_length=20)
    problem: str = Field(default="", max_length=300)
    severity: Literal["mild", "moderate", "severe"] = "mild"
    medications: str | None = Field(default=None, max_length=500)
    is_pilot: bool | None = None
    self_check: list[bool] = Field(default_factory=list, max_length=6)
    used_before: list[str] = Field(default_factory=list, max_length=40)
    plan: PlanName = "HealthSpring_2026_Flex"
    in_california: bool = True
    allowance: float | None = Field(default=None, ge=0, le=5000)

    @property
    def missing(self) -> list[str]:
        needed = {
            "age group": self.age_group,
            "allergies": self.allergies,
            "current medicines": self.medications,
            "flying": self.is_pilot,
        }
        return [name for name, value in needed.items() if value is None]


class Contact(Strict):
    name: str = Field(min_length=2, max_length=100)
    birth_date: date
    member_id: str = Field(min_length=4, max_length=40)
    address: str = Field(min_length=8, max_length=200)
    state: str = Field(pattern=r"^[A-Z]{2}$")


class Checkout(Strict):
    confirmation: str
    contact: Contact
    part_b_d_confirmed: bool = False
    flex_token: str | None = None
    card_token: str | None = None
    reviewed: str = Field(max_length=64)  # fingerprint of the order the member was looking at


class Payment(BaseModel):
    flex_cents: int = 0
    card_cents: int = 0
    tax_cents: int | None = None
    auth_codes: list[str] = Field(default_factory=list)
    simulated: bool = True


class Session(BaseModel):
    id: str
    trace_id: str
    consent_version: str
    consent_at: str
    intake: Intake = Field(default_factory=Intake)
    sales: SalesSession = Field(default_factory=SalesSession)
    approval_id: str | None = None
    payment_tokens: dict[str, str] = Field(default_factory=dict)  # token -> kind
    shown: list[str] = Field(default_factory=list)
    order_id: str | None = None
    order: dict[str, Any] | None = None
    card_files: dict[str, str] = Field(default_factory=dict)
    critic: list[dict[str, Any]] = Field(default_factory=list)


def _trouble(view: dict[str, Any]) -> bool:
    """The member can't simply buy this and use it."""
    fly = view["faa"] or {}
    grounded = fly.get("faa_status") == "NO_GO" or fly.get("clearance_required")
    return bool(view["blocked"] or view["unverified"] or grounded or not view["covered"])


class Service:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.crypto = Crypto(settings)
        self.store = Store(settings.data_dir / "safeotc.db", self.crypto)
        self.objects = open_store(settings, self.crypto)
        self.catalog = get_catalog()
        self.registry = get_registry(self.catalog)
        self.chat_agent = SalesAgent(self.catalog)
        self.evals = Evaluator(
            EvalStore(settings.data_dir / "evals.db", self.crypto.seal, self.crypto.open),
            clean=self._clean_trace,
            on_alert=lambda a: self.store.audit(
                session_id="site", trace_id=uuid.uuid4().hex, actor="agent:evaluator",
                event="evaluation_alert", detail=a,
            ),
        )  # fmt: skip
        self._locks = [threading.Lock() for _ in range(64)]
        self._catalog_words = " ".join(p.name.lower() for p in self.catalog.products)

    # --- tracing ----------------------------------------------------------------------

    def run(self, name: str, session: Session | None, given: Any = None):
        """Record this request as a trace, or as a step of the one already running."""
        owner = session.id if session else "studio"
        return tracing.run(name, session_id=owner, input=given, sink=self.evals.record)

    def _clean_trace(self, trace: tracing.Trace) -> tracing.Trace:
        """Names, addresses and unknown medicines become tokens, as they do in the log."""
        parts = [
            {"input": s.input, "output": s.output, "error": s.error, "attributes": s.attributes}
            for s in trace.spans
        ]
        for s, part in zip(trace.spans, self.store.scrub(trace.session_id, parts), strict=True):
            s.input, s.output = part["input"], part["output"]
            s.error, s.attributes = part["error"], part["attributes"]
        return trace

    # --- sessions ---------------------------------------------------------------------

    def start(self, consent_version: str) -> tuple[Session, str]:
        if consent_version != CONSENT_VERSION:
            raise RefusedError("Please read and accept the current privacy notice.", 400)
        session = Session(
            id=f"ses_{secrets.token_hex(8)}",
            trace_id=uuid.uuid4().hex,
            consent_version=consent_version,
            consent_at=now(),
        )
        token = secrets.token_urlsafe(32)
        with self.store.write() as db:
            db.execute(
                "INSERT INTO sessions VALUES (?,?,?,?,?)",
                (session.id, digest(token), self._seal(session), now(), now()),
            )
        self.log(session, "member", "consent_given", detail={"consent_version": consent_version})
        return session, token

    def _seal(self, session: Session) -> str:
        return self.crypto.seal(session.model_dump(mode="json"), f"session:{session.id}")

    def load(self, token: str) -> Session:
        rows = self.store.rows("SELECT * FROM sessions WHERE token_sha256 = ?", digest(token))
        if not rows:
            raise RefusedError("Your session has ended. Please start again.", 401)
        return Session.model_validate(
            self.crypto.open(rows[0]["sealed"], f"session:{rows[0]['id']}")
        )

    def save(self, session: Session) -> None:
        with self.store.write() as db:
            self._update(db, session)

    def _update(self, db: sqlite3.Connection, session: Session) -> None:
        db.execute(
            "UPDATE sessions SET sealed = ?, updated_at = ? WHERE id = ?",
            (self._seal(session), now(), session.id),
        )

    @contextmanager
    def session(self, token: str) -> Iterator[Session]:
        """Load, change and save one session with no other request in between.

        Without the lock, two requests at once could each load the session, and the second save
        would erase what the first one stored, such as an allergy. Nothing is saved on an error.
        """
        with self._locks[int(digest(token)[:8], 16) % len(self._locks)]:
            session = self.load(token)
            yield session
            self.save(session)

    def log(
        self,
        session: Session,
        actor: str,
        event: str,
        verdict: str = "",
        detail: dict[str, Any] | None = None,
    ) -> None:
        self.store.audit(
            session_id=session.id,
            trace_id=session.trace_id,
            actor=actor,
            event=event,
            verdict=verdict,
            detail=detail,
        )

    def _open(self, session: Session) -> None:
        if session.order_id:
            raise RefusedError("This order is complete. Start a new session to order again.")

    # --- intake -----------------------------------------------------------------------

    def set_intake(self, session: Session, intake: Intake) -> SkillRun:
        self._open(session)
        intake.problem = redact_pii(intake.problem).redacted_text
        if intake.allergies is not None:
            intake.allergies = [redact_pii(a).redacted_text for a in intake.allergies]
        session.intake = intake
        profile = session.sales.profile
        profile.allergies, profile.allergy_classes = None, []
        if intake.allergies is not None:
            profile.allergies = []
            for text in intake.allergies:
                names, unknown = self.registry.read_list(text)
                classes = self.registry.find_classes(text)
                profile.allergy_classes += [c for c in classes if c not in profile.allergy_classes]
                profile.allergies += [n for n in (*names, *unknown) if n not in profile.allergies]
        profile.medications, profile.unrecognized_medications = None, []
        if intake.medications is not None:
            profile.medications, profile.unrecognized_medications = self.registry.read_list(
                intake.medications
            )
        profile.conditions = list(intake.conditions)
        profile.is_pilot = bool(intake.is_pilot)
        profile.used_before = [n for t in intake.used_before for n in self.registry.find(t)]
        profile.plan = intake.plan
        session.sales.allowance_cents = (
            None if intake.allowance is None else round(intake.allowance * 100)
        )
        context = self.context(session)
        self.log(
            session,
            "agent:orchestrator",
            "intake_updated",
            detail={
                "age_group": intake.age_group,
                "is_pilot": intake.is_pilot,
                "allergies_known": intake.allergies is not None,
                "medicines_known": intake.medications is not None,
                "still_missing": intake.missing,
                "plan": intake.plan,
            },
        )
        return run_skill("intake-screening", context, self._emit(session))

    def context(self, session: Session, cart: dict[str, int] | None = None) -> CheckContext:
        """Anonymous clinical flags. This is all that any agent or model ever receives."""
        i, p = session.intake, session.sales.profile
        tokens = [
            "a blood thinner"
            if self.registry.is_blood_thinner(m)
            else self.store.tokenize(session.id, "rx", m)
            for m in p.unrecognized_medications
        ]
        return CheckContext(
            cart=session.sales.cart if cart is None else cart,
            allergies=[
                a if self._known_allergen(a) else self.store.tokenize(session.id, "allergy", a)
                for a in p.allergies or []
            ],
            allergy_classes=p.allergy_classes,
            medications=p.medications or [],
            unrecognized_medications=tokens,
            conditions=p.conditions,
            problem=i.problem,
            severity=i.severity,
            age_group=i.age_group or "65_plus",
            pregnant=i.pregnant,
            is_pilot=p.is_pilot,
            self_check=i.self_check,
            used_before=p.used_before,
            plan=p.plan,
            in_california=i.in_california,
            allowance_cents=session.sales.allowance_cents,
        )

    def _known_allergen(self, name: str) -> bool:
        """True for an ingredient, a common allergen, or a word on a product. Anything else could
        be personal, so the checks and the packet get a token for it.
        """
        words = name.split()
        return (
            name in self.registry.ingredients
            or name in self.registry.fda
            or name in self._catalog_words
            or (bool(words) and all(ALLERGENS.fullmatch(w) for w in words))
        )

    def readable(self, session_id: str, value: Any) -> Any:
        """Put the names of medicines and allergens back in place of tokens.

        Only for the member's own screen and for the clinician who has to judge them. The log, the
        checks and the signed packet keep the tokens.
        """
        words = self.store.words(session_id, ("rx", "allergy"))
        words = {token: redact_pii(plain).redacted_text for token, plain in words.items()}

        def fill(v: Any) -> Any:
            if isinstance(v, str):
                for token, plain in words.items():
                    v = v.replace(token, plain)
                return v
            if isinstance(v, dict):
                return {k: fill(x) for k, x in v.items()}
            return [fill(x) for x in v] if isinstance(v, list) else v

        return fill(value)

    def _emit(self, session: Session):
        def emit(**event: Any) -> None:
            self.log(session, event["actor"], event["event"], event["verdict"], event["detail"])

        return emit

    # --- catalog ----------------------------------------------------------------------

    def product_view(self, session: Session, p: Product) -> dict[str, Any]:
        profile, contents = session.sales.profile, self.registry.contents(p.item_number)
        allergy = guard.allergy({p.item_number: 1}, profile, self.registry)
        fly = faa.check_items([p.item_number], profile, self.registry)
        aetna = profile.plan == "Aetna_Better_Health_OTC"
        covered = any(p.item_number in row["items"] for row in aetna_rules()["covered"])
        return {
            "item_number": p.item_number,
            "name": p.name,
            "category": p.category,
            "strength": p.strength,
            "packaging": p.packaging,
            "price": p.price,
            "price_cents": p.price_cents,
            "page": p.page,
            "part_b_d": p.part_b_d,
            "dual_purpose": p.dual_purpose,
            "ingredients": contents.text,
            "ingredient_basis": contents.basis,
            "unii": [i.unii for i in contents.ingredients if i.unii],
            "blocked": allergy.findings,
            "unverified": bool(allergy.unverified_items) and bool(profile.allergies),
            "faa": fly.model_dump() if profile.is_pilot else None,
            "covered": covered if aetna else True,
            "warning": california.warning_text(contents) if session.intake.in_california else "",
            "notices": california.notices(contents) if session.intake.in_california else [],
        }

    def swaps(self, session: Session, p: Product) -> list[dict[str, Any]]:
        """Up to two items without the problem this one has, from the same section, safest first.

        Only offered when the item is blocked by an allergy or a pilot can't simply fly on it.
        """

        if not _trouble(self.product_view(session, p)):
            return []
        mine = {i.base for i in self.registry.contents(p.item_number).ingredients}
        in_cart = {
            i.base
            for n in session.sales.cart
            if n != p.item_number
            for i in self.registry.contents(n).ingredients
        }
        found = []
        for q in self.catalog.products:
            theirs = {i.base for i in self.registry.contents(q.item_number).ingredients}
            if (
                q.category != p.category
                or q.item_number in session.sales.cart
                or not theirs
                or theirs & in_cart
                or q.for_children
            ):
                continue
            if _trouble(view := self.product_view(session, q)):
                continue
            rest = {n: k for n, k in session.sales.cart.items() if n != p.item_number}
            trial = guard.check_cart(
                {**rest, q.item_number: 1}, session.sales.profile, self.registry
            )
            if trial.passed:
                rank = (*self.risk(session, view), len(theirs), not theirs & mine, q.price_cents)
                found.append((rank, q.item_number, view))
        return [view for *_, view in sorted(found, key=lambda x: x[:2])[:2]]

    def risk(self, session: Session, view: dict[str, Any]) -> tuple[bool, ...]:
        """Fixed safety order for one item. Lower sorts first, and False is always safer."""
        profile, fly = session.sales.profile, view["faa"] or {}
        contents = self.registry.contents(view["item_number"])
        classes = {c for i in contents.ingredients for c in i.classes}
        return (
            bool(view["blocked"]),
            not view["covered"],
            fly.get("faa_status") == "NO_GO",
            bool(fly.get("clearance_required")),
            contents.basis in ("unknown", "uncertain"),
            view["dual_purpose"] and profile.plan == "HealthSpring_2026_Flex",  # needs a doctor
            "nsaid" in classes and bool(profile.conditions or profile.unrecognized_medications),
            bool(view["warning"] or view["notices"]),
            "sedating" in classes,
        )

    def starter(self, session: Session) -> list[dict[str, Any]]:
        """The safest match for each problem the member described. Nothing is added to the cart."""
        with self.run("suggest_items", session, {"problem": session.intake.problem}) as root:
            made = self._starter(session)
            root.output = {"items": [v["item_number"] for v in made]}
        return made

    @staticmethod
    def _for_child(session: Session, text: str) -> bool:
        return session.intake.age_group == "under_18" or mentions_child(text)

    def _starter(self, session: Session) -> list[dict[str, Any]]:
        picks: dict[str, dict[str, Any]] = {}
        for part in re.split(r"[,;.]|\b(?:and|plus|also|with)\b", session.intake.problem):
            if len(part := part.strip()) < 3:
                continue
            found = self.catalog.search(part, SearchFilters(), limit=24)
            if not self._for_child(session, part):
                found = [p for p in found if not p.for_children]
            views = [self.product_view(session, p) for p in found]
            views = [v for v in views if not any(self.risk(session, v))]
            for v in views[:5]:
                trial = dict.fromkeys([*picks, v["item_number"]], 1)
                if len(trial) > len(picks) and (
                    run_checks(self.context(session, trial)).verdict == "PASS"
                ):
                    picks[v["item_number"]] = {**v, "for": part}
                    break
        chosen_items = list(picks.values())[:3]
        self.log(
            session, "agent:orchestrator", "safest_picks_suggested",
            detail={"items": [v["item_number"] for v in chosen_items]},
        )  # fmt: skip
        return chosen_items

    def options(self, session: Session, report: CheckReport) -> list[dict[str, Any]]:
        """Ways to settle a problem order, safest first. The first is the default.

        Each option is run through every check before it is offered. A person still has to choose.
        """
        cart = session.sales.cart
        if report.verdict == "PASS" or not cart:
            return []
        flagged = [
            n
            for r in report.runs
            if r.result.verdict in ("BLOCK", "NEEDS_CLINICIAN")
            for n in r.result.items
        ]
        flagged = [n for n in dict.fromkeys(flagged) if n in cart]
        if not flagged:
            return []
        names = {n: p.name.split(" (")[0] for n in cart if (p := self.catalog.get(n))}
        kept = {n: q for n, q in cart.items() if n not in flagged}
        swapped, changes = dict(kept), []
        for n in flagged:
            product = self.catalog.get(n)
            better = [s for s in self.swaps(session, product) if s["item_number"] not in swapped]
            if better:
                swapped[better[0]["item_number"]] = cart[n]
                changes.append(f"{names[n]} becomes {better[0]['name']}, {better[0]['price']}")
        plans = []
        if len(changes) == len(flagged):
            plans.append(("swap", "Swap to a safer item", ". ".join(changes) + ".", swapped))
        left_out = f"Take out {' and '.join(names[n] for n in flagged)}."
        plans.append(("remove", "Leave it out", left_out, kept))
        declined = (self.approval(session, report) or {}).get("status") == "REJECTED"
        if report.verdict == "NEEDS_CLINICIAN" and not declined:
            plans.append(
                ("clinician", "Keep it and ask a clinician",
                 "A doctor or aviation medical examiner decides. You can't check out until then.",
                 dict(cart))
            )  # fmt: skip
        ranked = []
        for order, (kind, title, detail, items) in enumerate(plans):
            trial = run_checks(self.context(session, items)) if items else None
            verdict = trial.verdict if trial else "PASS"
            open_points = sum(
                len(r.result.findings)
                for r in (trial.runs if trial else ())
                if r.result.verdict in ("BLOCK", "NEEDS_CLINICIAN", "ERROR")
            )
            if verdict == "BLOCK":
                continue
            ranked.append(
                ((verdict != "PASS", open_points, order),
                 {"kind": kind, "title": title, "detail": detail, "cart": items,
                  "verdict": verdict})
            )  # fmt: skip
        ranked.sort(key=lambda x: x[0])
        return [{**option, "default": n == 0} for n, (_, option) in enumerate(ranked)]

    def choose(self, session: Session, kind: str) -> CheckReport:
        """Apply the option a person picked, and record whether it was the safest one."""
        with self.run("choose_option", session, {"kind": kind}) as root:
            made = self._choose(session, kind)
            root.output = {"verdict": made.verdict}
        return made

    def _choose(self, session: Session, kind: str) -> CheckReport:
        self._open(session)
        options = self.options(session, self.check(session))
        chosen = next((o for o in options if o["kind"] == kind), None)
        if chosen is None:
            raise RefusedError("That choice is no longer available. Review your order again.")
        self.log(
            session, "member", "option_chosen", chosen["verdict"],
            {"chosen": kind, "was_default": chosen["default"],
             "offered": [o["kind"] for o in options]},
        )  # fmt: skip
        if kind == "clinician":
            return self.check(session)
        return self.set_cart(session, chosen["cart"])

    def recommend(self, session: Session, query: str, max_price: float | None) -> list[dict]:
        with self.run("search_items", session, {"query": redact_pii(query).redacted_text}) as root:
            made = self._recommend(session, query, max_price)
            root.output = {"items": [v["item_number"] for v in made]}
        return made

    def _recommend(self, session: Session, query: str, max_price: float | None) -> list[dict]:
        query = redact_pii(query).redacted_text
        cents = None if max_price is None else round(max_price * 100)
        found = self.catalog.search(query, SearchFilters(max_price_cents=cents), limit=24)
        if not self._for_child(session, query):  # listed last, so never marked as the safest
            found.sort(key=lambda p: p.for_children)
        views = [self.product_view(session, p) for p in found]
        views.sort(key=lambda v: self.risk(session, v))  # stable: equally safe keep search order
        for n, v in enumerate(views):
            v["safest"] = n == 0 and not any(self.risk(session, v))
        self.log(
            session,
            "agent:orchestrator",
            "products_suggested",
            detail={
                "shown": [v["item_number"] for v in views],
                "blocked_by_allergy": [v["item_number"] for v in views if v["blocked"]],
                "no_go": [
                    v["item_number"]
                    for v in views
                    if v["faa"] and v["faa"]["faa_status"] == "NO_GO"
                ],
                "source": self.catalog.data.source_doc,
            },
        )
        return views

    # --- cart and checks --------------------------------------------------------------

    def set_cart(self, session: Session, items: dict[str, int]) -> CheckReport:
        self._open(session)
        for number, quantity in items.items():
            if self.catalog.get(number) is None:
                raise RefusedError(f"Item {number} is not in the catalog.", 404)
            if not 1 <= quantity <= MAX_QUANTITY:
                raise RefusedError(f"Quantity must be 1 to {MAX_QUANTITY}.", 400)
        before = dict(session.sales.cart)
        session.sales.cart = dict(items)
        self.log(session, "member", "cart_changed", detail={"before": before, "after": items})
        return self.check(session)

    def check(self, session: Session) -> CheckReport:
        context = self.context(session)
        lines = [ln.product.quote for ln in self.catalog.total(context.cart).lines]
        context.shown_text = "\n".join(
            f"#{q.split(' ', 1)[0]} {q.rsplit(' ', 1)[1]}" for q in lines
        )
        # One round of checks is logged completely or not at all.
        with self.run("review_order", session) as root, self.store.write():
            report = run_checks(context, self._emit(session), session.trace_id)
            text = "\n".join(x for r in report.runs for x in (*r.result.findings, *r.result.advice))
            if text and text not in session.shown:
                session.shown = [*session.shown[-9:], text]
            self.log(
                session,
                "agent:orchestrator",
                "checks_completed",
                report.verdict,
                {
                    "cart_sha256": report.cart_sha256,
                    "verdicts": {r.skill: r.result.verdict for r in report.runs},
                },
            )
            root.output = {"verdict": report.verdict}
        return report

    # --- clinician approval -----------------------------------------------------------

    def _approval(self, approval_id: str) -> dict[str, Any]:
        rows = self.store.rows("SELECT body FROM approvals WHERE id = ?", approval_id)
        if not rows:
            raise RefusedError("That approval was not found.", 404)
        return json.loads(rows[0]["body"])

    def approval_view(self, approval_id: str) -> dict[str, Any]:
        """A request as a person reads it. The signed packet inside is left exactly as signed."""
        row = self.store.rows("SELECT * FROM approvals WHERE id = ?", approval_id)
        body = self._approval(approval_id)
        return {**body, "reasons": self.readable(row[0]["session_id"], body["reasons"])}

    def approval(self, session: Session, report: CheckReport) -> dict[str, Any] | None:
        """The current request, or None if there is none for exactly this order."""
        if not session.approval_id:
            return None
        body = self._approval(session.approval_id)
        return body if body["cart_sha256"] == report.cart_sha256 else None

    def request_approval(self, session: Session) -> dict[str, Any]:
        self._open(session)
        report = self.check(session)
        if report.verdict == "BLOCK":
            raise RefusedError("Fix the blocked items first. A clinician can't approve them.")
        if report.verdict == "PASS":
            raise RefusedError("This order doesn't need a clinician.")
        if existing := self.approval(session, report):
            return existing
        # A decline stands for this exact order, even after the cart was changed and changed back.
        for row in self.store.rows(
            "SELECT body FROM approvals WHERE session_id = ? AND status = 'REJECTED'", session.id
        ):
            if (body := json.loads(row["body"]))["cart_sha256"] == report.cart_sha256:
                session.approval_id = body["id"]
                return body
        approval_id, created = f"apr-{secrets.token_hex(8)}", now()
        bundle = build_bundle(
            approval_id,
            self.store.tokenize(session.id, "patient", session.id).replace("_", "-"),
            self.context(session),
            report,
            self.catalog,
            self.registry,
            created,
        )
        body = {
            "id": approval_id,
            "status": "PENDING",
            "created_at": created,
            "cart_sha256": report.cart_sha256,
            "reasons": reasons(report),
            "decisions": {},
            "bundle": bundle,
            "signature": {
                "algorithm": "Ed25519",
                "public_key": self.crypto.public_key,
                "value": self.crypto.sign(bundle),
            },
        }
        with self.store.write() as db:
            db.execute(
                "INSERT INTO approvals VALUES (?,?,?,?,?)",
                (approval_id, session.id, "PENDING", json.dumps(body), created),
            )
        session.approval_id = approval_id
        self.log(
            session,
            "agent:approval",
            "approval_requested",
            "PENDING",
            {
                "approval_id": approval_id,
                "roles": sorted(body["reasons"]),
                "bundle_sha256": digest(bundle),
            },
        )
        return body

    def decide(
        self,
        approval_id: str,
        role: str,
        approve: bool,
        reviewer: str,
        simulated: bool,
        note: str = "",
    ) -> dict[str, Any]:
        """Record one clinician's decision. Every role that was asked must approve."""
        with self.store.lock:
            body = self._approval(approval_id)
            if body["status"] != "PENDING":
                raise RefusedError(f"This request is already {body['status'].lower()}.")
            if role not in body["reasons"]:
                raise RefusedError(f"This request doesn't need {role} review.", 400)
            if not self.crypto.verify(body["bundle"], body["signature"]["value"]):
                raise RefusedError("The packet's signature does not match its content.")
            body["decisions"][role] = {
                "approved": approve,
                "reviewer": reviewer,
                "at": now(),
                "simulated": simulated,
                "note": redact_pii(note).redacted_text,
            }
            approved = all(body["decisions"].get(r, {}).get("approved") for r in body["reasons"])
            body["status"] = "REJECTED" if not approve else "APPROVED" if approved else "PENDING"
            row = self.store.rows("SELECT session_id FROM approvals WHERE id = ?", approval_id)[0]
            with self.store.write() as db:
                db.execute(
                    "UPDATE approvals SET status = ?, body = ? WHERE id = ?",
                    (body["status"], json.dumps(body), approval_id),
                )
            self.store.audit(
                session_id=row["session_id"],
                trace_id=self._trace(row["session_id"]),
                actor=f"clinician:{role}",
                event="approval_decided",
                verdict=body["status"],
                detail={"approval_id": approval_id, "approved": approve, "simulated": simulated},
            )
        return body

    def _trace(self, session_id: str) -> str:
        rows = self.store.rows(
            "SELECT trace_id FROM audit WHERE session_id = ? LIMIT 1", session_id
        )
        return rows[0]["trace_id"] if rows else ""

    # --- payment and order ------------------------------------------------------------

    def payment_token(self, session: Session, kind: Literal["flex", "card"]) -> dict[str, str]:
        """Stand-in for a payment provider's hosted form. No card number is ever collected."""
        token = f"tok_{kind}_{secrets.token_hex(6)}"
        session.payment_tokens[token] = kind
        self.log(session, "agent:checkout", "payment_token_issued", detail={"kind": kind})
        name = "HealthSpring Flex Card" if kind == "flex" else "Visa"
        return {
            "token": token,
            "label": f"{name} •••• {secrets.randbelow(9000) + 1000} (simulated)",
        }

    def quote(self, session: Session) -> dict[str, Any]:
        total = self.catalog.total(session.sales.cart, session.sales.allowance_cents)
        subtotal = total.subtotal_cents
        flex = min(subtotal, session.sales.allowance_cents or 0)
        rate = self.settings.tax_rate
        tax = None if rate is None else round(subtotal * rate)
        return {
            "lines": [
                {
                    "item_number": ln.product.item_number,
                    "name": ln.product.name,
                    "quantity": ln.quantity,
                    "price": ln.product.price,
                    "total": format_cents(ln.total_cents),
                }
                for ln in total.lines
            ],
            "subtotal_cents": subtotal,
            "flex_cents": flex,
            "card_cents": subtotal - flex + (tax or 0),
            "tax_cents": tax,
            "part_b_d": [ln.product.item_number for ln in total.lines if ln.product.part_b_d],
        }

    def fingerprint(self, session: Session, report: CheckReport) -> str:
        """Identifies the exact order, answers and price split a member is looking at."""
        return digest([report.cart_sha256, self.quote(session)])

    def checkout(self, session: Session, request: Checkout) -> dict[str, Any]:
        with self.run("checkout", session, {"cart": session.sales.cart}) as root:
            made = self._checkout(session, request)
            root.output = {"status": "completed", "approval": self._ruling(made)}
        return made

    def _ruling(self, order: dict[str, Any]) -> str:
        return self._approval(order["approval_id"])["status"] if order["approval_id"] else ""

    def _checkout(self, session: Session, request: Checkout) -> dict[str, Any]:
        self._open(session)
        if request.confirmation.strip().upper() != CONFIRM:
            raise RefusedError(f"Type {CONFIRM} to finish.", 400)
        if not session.sales.cart:
            raise RefusedError("Your cart is empty.", 400)
        if session.intake.missing:
            raise RefusedError(
                f"Please finish the questions first: {', '.join(session.intake.missing)}."
            )
        report = self.check(session)
        if report.verdict == "BLOCK":
            raise RefusedError("A safety or coverage check blocks this order.")
        approval = self.approval(session, report)
        if report.verdict == "NEEDS_CLINICIAN" and (approval or {}).get("status") != "APPROVED":
            raise RefusedError("This order needs a clinician's approval first.")
        if request.reviewed != self.fingerprint(session, report):
            raise RefusedError("Your order changed after you reviewed it. Review it again.")
        quote, aetna = self.quote(session), session.intake.plan == "Aetna_Better_Health_OTC"
        if quote["part_b_d"] and not aetna and not request.part_b_d_confirmed:
            raise RefusedError("Confirm the Medicare Part B/D statement first.", 400)

        self._check_age(session, request.contact.birth_date)
        self._check_state(session, request.contact)

        # Clinician-approved conflicts are no longer open problems for the card and the scores.
        checks = guard.check_cart(session.sales.cart, session.sales.profile, self.registry)
        if approval:
            session.sales.profile.provider_approved = checks.conflict_keys

        payment = Payment(tax_cents=quote["tax_cents"])
        if not aetna:
            payment.flex_cents, payment.card_cents = quote["flex_cents"], quote["card_cents"]
            for cents, token, kind in (
                (payment.flex_cents, request.flex_token, "flex"),
                (payment.card_cents, request.card_token, "card"),
            ):
                if cents and session.payment_tokens.get(token or "") != kind:
                    raise RefusedError(f"Add a {kind} payment token first.", 400)
                if cents:
                    payment.auth_codes.append(f"SIM-{kind.upper()}-{secrets.token_hex(3).upper()}")

        contact, today = request.contact, date.today()
        end = quarter_end(today)
        quarter = f"{end.year}-Q{end.month // 3}"
        order_id = f"ORD-{secrets.token_hex(4).upper()}"
        tokens = {
            kind: self.store.tokenize(session.id, kind, value)
            for kind, value in (
                ("name", contact.name),
                ("dob", contact.birth_date.isoformat()),
                ("member", contact.member_id),
                ("address", f"{contact.address}, {contact.state}"),
            )
        }
        order = {
            "order_id": order_id,
            "simulated": True,
            "type": "PRESCRIPTION_LIST" if aetna else "OTC_ORDER",
            "placed_at": now(),
            "quarter": quarter,
            "ship_to": tokens,
            "member_id_masked": f"•••• {contact.member_id[-4:]}",
            "lines": quote["lines"],
            "subtotal": format_cents(quote["subtotal_cents"]),
            "payment": payment.model_dump(),
            "delivery": None if aetna else self._delivery(today),
            "approval_id": approval["id"] if approval else None,
        }
        session.order_id, session.order = order_id, order
        session.sales.status = "completed"
        with self.store.lock:
            ref = self.crypto.blind_index(contact.member_id)
            if self.store.rows(
                "SELECT 1 FROM orders WHERE member_ref = ? AND quarter = ?", ref, quarter
            ):
                raise RefusedError(
                    "The benefit allows one delivery order a quarter, and yours is used."
                )
            sealed = self.crypto.seal(order, f"order:{order_id}")
            with self.store.write() as db:
                db.execute(
                    "INSERT INTO orders VALUES (?,?,?,?,?,?)",
                    (order_id, session.id, ref, quarter, sealed, now()),
                )
                self._update(db, session)  # the order and the session change together or not at all
        self.log(
            session,
            "agent:checkout",
            "order_completed",
            "COMPLETED",
            {
                "order_id": order_id,
                "simulated": True,
                "subtotal": order["subtotal"],
                "flex_cents": payment.flex_cents,
                "card_cents": payment.card_cents,
                "consent_version": session.consent_version,
                "approval": (approval or {}).get("status", "NOT_REQUIRED"),
            },
        )
        self._make_card(session)
        self.review(session)
        return order

    def _check_age(self, session: Session, birth_date: date) -> None:
        """The birth date must agree with the age group every check was based on."""
        age = california.age_on(birth_date, date.today())
        group = "under_18" if age < california.ADULT else "18_to_64" if age < 65 else "65_plus"
        if not 0 <= age <= 120 or group != session.intake.age_group:
            self.log(session, "agent:checkout", "age_mismatch", "BLOCK")
            raise RefusedError(
                "The date of birth doesn't match the age you chose. Correct one of them, so the "
                "checks use the right age."
            )

    def _check_state(self, session: Session, contact: Contact) -> None:
        """A California delivery needs the California checks, whatever was answered earlier."""
        looks_californian = contact.state == "CA" or CALIFORNIA_ADDRESS.search(contact.address)
        if looks_californian and not session.intake.in_california:
            self.log(session, "agent:checkout", "state_mismatch", "BLOCK")
            raise RefusedError(
                "This address is in California, but you answered that you don't live there. "
                "Correct one of them, so the right rules apply."
            )

    @staticmethod
    def _delivery(start: date) -> dict[str, str]:
        """Five to seven business days (catalog page 3). Weekends are skipped, holidays are not."""
        days, day = [], start
        while len(days) < 7:
            day += timedelta(days=1)
            if day.weekday() < 5:
                days.append(day)
        return {
            "earliest": days[4].isoformat(),
            "latest": days[6].isoformat(),
            "text": "5–7 business days, free delivery",
        }

    # --- creative studio --------------------------------------------------------------

    def _make_card(self, session: Session) -> None:
        made = create_card(
            session.sales.cart,
            session.sales.profile,
            self.registry,
            session.sales.allowance_cents,
            ordered=session.intake.plan != "Aetna_Better_Health_OTC",
        )
        session.critic = [v.model_dump() for v in made.history]
        for n, verdict in enumerate(made.history, 1):
            self.log(
                session, "agent:critic", "card_reviewed", verdict.status,
                {"round": n, "notes": verdict.revision_notes or "",
                 "tone": verdict.brand_tone_score},
            )  # fmt: skip
        if made.verdict.status != "APPROVED":
            return
        files = {
            "image": self.objects.put(draw_card(made.card), "png", "image/png"),
            "pdf": self.objects.put(card_pdf(made.card), "pdf", "application/pdf"),
        }
        # The critic checks that the designer handed over a working link, not raw bytes.
        link = self.objects.link(files["image"])
        opened = self.objects.read(files["image"])[:8] == b"\x89PNG\r\n\x1a\n"
        ok = link.startswith("http") and opened
        self.log(
            session, "agent:designer", "card_image_stored", "APPROVED" if ok else "NEEDS_REVISION",
            {"image_sha256": digest(files["image"]), "delivered_as": "signed link, 15 minutes"},
        )  # fmt: skip
        if ok:
            session.card_files = files

    def card_links(self, session: Session) -> dict[str, str]:
        return {kind: self.objects.link(name) for kind, name in session.card_files.items()}

    def studio_options(self) -> dict[str, Any]:
        rules = california.california()
        return {
            "needs": {k: v["label"] for k, v in editions.config()["needs"].items()},
            "presets": [editions.Audience(**p).model_dump() for p in editions.config()["presets"]],
            "rules": rules["rules"],
            "checked_on": rules["checked_on"].isoformat(),
        }

    def make_edition(self, audience: editions.Audience) -> dict[str, Any]:
        """A catalog edition for a group of people. It never reads member records."""
        with self.run("make_edition", None, audience) as root:
            made = self._make_edition(audience)
            root.output = {"status": made["status"]}
        return made

    def _make_edition(self, audience: editions.Audience) -> dict[str, Any]:
        trace_id = uuid.uuid4().hex

        def log(actor: str, event: str, verdict: str = "", **detail: Any) -> None:
            self.store.audit(
                session_id="studio", trace_id=trace_id, actor=actor, event=event,
                verdict=verdict, detail=detail,
            )  # fmt: skip

        try:
            made = editions.create_edition(audience, self.registry)
        except editions.UnknownPreferenceError as e:
            raise RefusedError(str(e), 400) from None
        edition = made.edition
        log(
            "agent:strategist", "edition_planned", audience=audience.model_dump(),
            chosen=[p.item_number for s in edition.sections for p in s.picks],
            left_out={x.item_number: x.reasons for x in edition.left_out},
        )  # fmt: skip
        for n, verdict in enumerate(made.history, 1):
            log(
                "agent:critic", "edition_reviewed", verdict.status,
                round=n, notes=verdict.revision_notes or "",
            )  # fmt: skip
        if made.approved:
            name = self.objects.put(
                editions.edition_pdf(edition, self.catalog), "pdf", "application/pdf"
            )
            log("agent:designer", "edition_rendered", page_sha256=digest(made.html))
            with self.store.write() as db:
                db.execute(
                    "INSERT INTO editions VALUES (?,?,?,?,?,?)",
                    (trace_id, name, "HELD", "", "", now()),
                )
        return {
            "status": "HELD" if made.approved else "FAILED",
            "approved": made.approved,
            "html": made.html if made.approved else "",
            "critic": [v.model_dump() for v in made.history],
            "left_out": [x.model_dump() for x in edition.left_out],
            "empty_needs": edition.empty_needs,
            "trace_id": trace_id,
        }

    def decide_edition(
        self, edition_id: str, release: bool, reviewer: str, note: str
    ) -> dict[str, str]:
        """A person releases a held catalog or sends it back. It stays held until someone does."""
        with self.store.write() as db:
            row = db.execute("SELECT * FROM editions WHERE id = ?", (edition_id,)).fetchone()
            if row is None:
                raise RefusedError("That catalog was not found.", 404)
            if row["status"] != "HELD":
                raise RefusedError(f"This catalog was already {row['status'].lower()}.")
            status = "RELEASED" if release else "RETURNED"
            note = redact_pii(note).redacted_text
            db.execute(
                "UPDATE editions SET status = ?, reviewer = ?, note = ? WHERE id = ?",
                (status, reviewer, note, edition_id),
            )
        self.store.audit(
            session_id="studio", trace_id=edition_id, actor="human:compliance",
            event="edition_decided", verdict=status, detail={"note": note},
        )  # fmt: skip
        return {"status": status, "file": self.objects.link(row["file"]) if release else ""}

    def make_kit(self, numbers: list[str], demo_data: bool = False) -> dict[str, Any]:
        """Drafts of chosen items for every sales channel. Nothing is published."""
        with self.run("make_kit", None, {"items": numbers, "demo_data": demo_data}) as root:
            made = self._make_kit(numbers, demo_data)
            root.output = {"status": made["status"], "problems": made["problems"]}
        return made

    def _make_kit(self, numbers: list[str], demo_data: bool = False) -> dict[str, Any]:
        trace_id = uuid.uuid4().hex

        def log(actor: str, event: str, verdict: str = "", **detail: Any) -> None:
            self.store.audit(
                session_id="studio", trace_id=trace_id, actor=actor, event=event,
                verdict=verdict, detail=detail,
            )  # fmt: skip

        try:
            with self.store.write() as db:
                kit = publisher.run(numbers, self.registry, log=log, demo_data=demo_data)
                if kit.status == "HELD":
                    name = self.objects.put(kit.zip(), "zip", "application/zip")
                    db.execute(
                        "INSERT INTO editions VALUES (?,?,?,?,?,?)",
                        (trace_id, name, "HELD", "", "", now()),
                    )
        except UnknownItemError as e:
            raise RefusedError(str(e), 400) from None
        held = kit.status == "HELD"
        return {
            "status": kit.status,
            "problems": kit.problems,
            "channels": kit.readiness,
            "market": kit.market if held else {},
            "pages": [self._preview(kit.files, n) for n in kit.items] if held else [],
            "trace_id": trace_id,
        }

    def _preview(self, files: dict[str, str], number: str) -> dict[str, str]:
        """One product page that works on its own: picture inside, link to other pages removed."""
        page = files[f"items/{number}.html"]
        page = page.replace(f"../{relative_path(number)}", data_uri(number))
        page = page.replace(' href="../index.html"', "")
        return {"item": number, "name": self.catalog.get(number).name, "html": page}

    # --- chat, feedback and quality ---------------------------------------------------

    def chat(self, session: Session, text: str) -> str:
        """Answer one message. The trace keeps the state before it, so a test can replay it."""
        self._open(session)
        session.sales.for_child = session.intake.age_group == "under_18"
        given = {
            "intake": session.intake.model_dump(mode="json"),
            "sales": session.sales.model_dump(mode="json", exclude={"messages", "session_id"}),
            "messages": [redact_pii(text).redacted_text],
        }
        with self.run("chat", session, given) as root:
            root.output = answer = self._chat(session, text)
            root.attributes["cart"] = session.sales.cart
            if self._holds_health_details(session, text):
                tracing.mark_private()
        return answer

    def _holds_health_details(self, session: Session, text: str) -> bool:
        """True if the member has told us anything about their health, now or before."""
        i, p = session.intake, session.sales.profile
        return bool(
            redact_pii(text).pii_found
            or read_profile(text, self.registry)[0].found
            or understand(text, self.catalog).intent in ("medical_question", "emergency")
            or i.allergies or i.medications or i.conditions or i.problem or i.pregnant
            or p.allergies or p.allergy_classes or p.medications or p.unrecognized_medications
            or p.conditions
        )  # fmt: skip

    def _chat(self, session: Session, text: str) -> str:
        before, flies = dict(session.sales.cart), session.intake.is_pilot
        intent = understand(redact_pii(text).redacted_text, self.catalog).intent
        if intent in ("checkout", "complete", "cancel"):
            answer = (
                "Please use the **Review** and **Checkout** steps for that, so every check and "
                "approval is applied to your order."
            )
            session.sales.messages += [
                Message(role="member", text=redact_pii(text).redacted_text[:1000]),
                Message(role="agent", text=answer),
            ]
        else:
            answer = self.chat_agent.reply(session.sales, text)
            if flies and not session.sales.profile.is_pilot:
                # Turning a safety check off takes a deliberate answer, not a remark in chat.
                session.sales.profile.is_pilot = True
                answer = answer.replace(PILOT_OFF, PILOT_STAYS_ON)
                session.sales.messages[-1].text = answer
        with tracing.span("reply_guard", "guardrail") as step:
            # Runs before the member sees the answer. Evaluation happens after, which is too late.
            step.output = {"wrong": (wrong := price_errors(answer.replace("*", ""), self.catalog))}
        if wrong:
            answer = session.sales.messages[-1].text = HELD_REPLY
            self.log(session, "agent:service", "reply_held", "BLOCK", {"wrong": wrong})
        self._sync_intake(session)
        self.log(
            session, "agent:service", "chat_reply",
            detail={"intent": intent, "cart_changed": before != session.sales.cart},
        )  # fmt: skip
        return answer

    @staticmethod
    def _sync_intake(session: Session) -> None:
        """Keep the guided answers in step with what the member said in chat."""
        p, i = session.sales.profile, session.intake
        if p.allergies is not None:
            i.allergies = [*p.allergies, *p.allergy_classes]
        if p.medications is not None:
            i.medications = ", ".join([*p.medications, *p.unrecognized_medications])
        if p.is_pilot:
            i.is_pilot = True
        i.conditions = list(p.conditions)
        i.plan, i.used_before = p.plan, p.used_before
        cents = session.sales.allowance_cents
        i.allowance = None if cents is None else min(cents / 100, 5000)

    def review(self, session: Session, rating: int | None = None, comment: str = "") -> dict:
        metrics = qa.evaluate(session.sales, self.registry, session.shown)
        comment = self.store.scrub(session.id, comment[:500])
        with self.store.write() as db:
            db.execute(
                "INSERT OR REPLACE INTO reviews VALUES (?,?,?,?,?,?)",
                (
                    session.id,
                    metrics.model_dump_json(),
                    json.dumps(session.critic),
                    rating,
                    comment,
                    now(),
                ),
            )
        self.log(
            session, "agent:quality", "session_scored",
            detail={**metrics.model_dump(), "member_rating": rating},
        )  # fmt: skip
        if rating and rating <= 2:
            self.evals.bad_feedback(session.id)
        return metrics.model_dump()

    def dashboard(self) -> dict[str, Any]:
        rows = [dict(r) for r in self.store.rows("SELECT * FROM reviews ORDER BY created_at DESC")]
        for r in rows:
            r["metrics"], r["critic"] = json.loads(r["metrics"]), json.loads(r["critic"])
        count = len(rows)

        def mean(key: str) -> float | None:
            return round(sum(r["metrics"][key] for r in rows) / count, 1) if count else None

        def share(key: str) -> float | None:
            return round(100 * sum(r["metrics"][key] for r in rows) / count) if count else None

        ratings = [r["rating"] for r in rows if r["rating"]]
        verdicts = self.store.rows(
            "SELECT actor, verdict, COUNT(*) AS n FROM audit WHERE event = 'skill_run' "
            "GROUP BY actor, verdict"
        )
        return {
            "sessions_scored": count,
            "sessions_started": self.store.rows("SELECT COUNT(*) AS n FROM sessions")[0]["n"],
            "grounding": mean("grounding_adherence_score"),
            "tone_estimate": mean("empathy_and_tone_score"),
            "csat_estimate": mean("predicted_csat"),
            "member_rating": round(sum(ratings) / len(ratings), 1) if ratings else None,
            "ratings": len(ratings),
            "safety_pass": share("safety_allergy_check_passed"),
            "faa_pass": share("faa_compliance_verified"),
            "plan_pass": share("insurance_qll_verified"),
            "resolved": share("first_contact_resolution"),
            "skill_verdicts": [
                {
                    "skill": r["actor"].removeprefix("skill:"),
                    "verdict": r["verdict"],
                    "count": r["n"],
                }
                for r in verdicts
            ],
            "recent": rows[:20],
            "audit": self.store.verify_audit(),
        }
