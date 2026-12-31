"""HealthSpring customer service sales agent.

The agent decides *what* to say from the member's intent and fills in every product,
price and rule from the catalog. No language model writes member-facing text, so the
agent cannot invent an item, a price or a benefit.
"""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Callable
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

from src import basket, tracing
from src.catalog.models import Product, format_cents
from src.catalog.store import (
    MAX_QUANTITY,
    CartTotal,
    Catalog,
    SearchFilters,
    quarter_end,
)
from src.products import get_products
from src.safety import faa, guard, insurance
from src.safety.intake import ProfileUpdate, apply, describe, read_profile
from src.safety.registry import get_registry
from src.safety.schemas import MemberProfile, SafetyCheckResult
from src.sales.understanding import Understanding, understand
from src.security.injection_detector import detect_injection
from src.security.pii_redactor import PII_PATTERNS, redact_pii
from src.supplements import finder
from src.supplements.models import get_guide
from src.supplements.updates import get_updates, warned

logger = logging.getLogger(__name__)

PAGE_SIZE = 5
PILOT_OFF = "OK, I won't show the FAA checks for pilots."
_ASKS_IF_SAFE = re.compile(
    r"\b(?:can|may|could|should|is it|ok(?:ay)?|safe|mix|combine|together|interact|how much|"
    r"how many)\b.*\b(?:take|taking|use|using|with|fly|flying|safe|together|mix|combine)\b",
    re.I,
)
_RECALL = re.compile(
    r"\brecall(?:s|ed)\b|\b(?:an?|any|the|fda|product|on|under) recall\b|"
    r"\bfda (?:warning|alert|list)s?\b",
    re.I,
)
# Item category -> a related item to look for. Each is offered once per conversation.
PAIRINGS = {
    "Cold & Flu": "digital thermometer",
    "Allergy": "eye drops",
    "Diabetes Care": "diabetic foot cream",
    "First Aid": "adhesive bandages",
    "Pain Relievers & Fever Reducers": "hot/cold pack",
}


class Message(BaseModel):
    role: Literal["member", "agent"]
    text: str
    at: datetime = Field(default_factory=datetime.now)


class SalesSession(BaseModel):
    session_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    status: Literal["shopping", "confirming", "completed", "cancelled"] = "shopping"
    cart: dict[str, int] = Field(default_factory=dict)
    allowance_cents: int | None = None
    exclude_part_b_d: bool = False
    exclude_dual_purpose: bool = False
    for_child: bool = False  # the order is for someone under 18
    last_query: str = ""
    last_filters: dict = Field(default_factory=dict)
    last_results: list[str] = Field(default_factory=list)  # items on screen, in order
    shown: int = 0
    offered: list[str] = Field(default_factory=list)
    escalated: bool = False
    llm_available: bool = True
    profile: MemberProfile = Field(default_factory=MemberProfile)
    awaiting_profile: bool = False  # we just asked about allergies and medicines
    profile_skipped: bool = False
    held: dict[str, int] = Field(default_factory=dict)  # waiting for a provider's approval
    messages: list[Message] = Field(default_factory=list)


class SalesAgent:
    """Handles one member message at a time against a ``SalesSession``."""

    def __init__(
        self,
        catalog: Catalog,
        fallback: Callable[[str], Understanding] | None = None,
        today: Callable[[], date] = date.today,
    ) -> None:
        self.catalog = catalog
        self.registry = get_registry(catalog)
        self.fallback = fallback
        self.today = today

    # --- entry points -----------------------------------------------------------------

    def greeting(self) -> str:
        d = self.catalog.data
        return (
            f"Hello! I'm the {d.brand} OTC shopping assistant. I'm an automated assistant, not a "
            f"person. I can help you find items in the {d.plan_year} catalog, check prices and "
            "build your order.\n\n"
            "What do you need today? You can say things like *something for a stuffy nose under "
            "$15*, *add 2 of 1004*, or *do unused dollars roll over?*\n\n"
            "Tell me about any **allergies**, **medicines you take**, or if you **fly aircraft**, "
            "and I'll check each item against them.\n\n"
            "Please don't share your card number or member ID here."
        )

    def reply(self, session: SalesSession, text: str) -> str:
        """Process one message, update ``session`` in place and return the answer."""
        text = text.strip()[:1000]
        if not text:
            return "Please type a question or an item number."
        safe_text, private = self._redact(text)
        session.messages.append(Message(role="member", text=safe_text))

        if detect_injection(safe_text).injection_detected:
            answer = "I can only help with the OTC catalog and your order. What do you need?"
        elif session.status in ("completed", "cancelled"):
            answer = "This order is closed. Select **New conversation** to start another one."
        else:
            answer = self._answer(session, safe_text, use_model=not private)
        if private:
            answer = (
                "For your safety I removed the personal details from your message. Please don't "
                "share them here.\n\n" + answer
            )
        session.messages.append(Message(role="agent", text=answer))
        return answer

    def cart_total(self, session: SalesSession) -> CartTotal:
        return self.catalog.total(session.cart, session.allowance_cents)

    # --- understanding ----------------------------------------------------------------

    def _redact(self, text: str) -> tuple[str, bool]:
        """Mask personal data. A run of four valid item numbers looks like a card number."""
        card = next(p for p, kind, _ in PII_PATTERNS if kind == "CREDIT_CARD")
        match = re.search(card, text)
        if match and all(self.catalog.get(n) for n in re.findall(r"\d{4}", match[0])):
            return text, False
        result = redact_pii(text)
        return result.redacted_text, result.pii_found

    def _answer(self, session: SalesSession, text: str, use_model: bool = True) -> str:
        confirming = session.status == "confirming"
        u = understand(text, self.catalog, confirming=confirming)
        if u.intent in ("emergency", "complete", "cancel", "human"):
            return self._dispatch(session, u)
        update, rest = read_profile(text, self.registry, asked=session.awaiting_profile)
        if not update.found:
            return self._route(session, u, text, use_model)
        # The member told us about their health. That never goes to the language model.
        session.status = "shopping"
        note = self._learn(session, update)
        if session.awaiting_profile and (session.profile.complete or session.profile_skipped):
            session.awaiting_profile = False
            return "\n\n".join(p for p in (note, self._on_checkout(session, u)) if p)
        if not rest:
            return note
        answer = self._route(session, understand(rest, self.catalog), rest, use_model=False)
        return f"{note}\n\n{answer}" if note else answer

    def _route(self, session: SalesSession, u: Understanding, text: str, use_model: bool) -> str:
        if _RECALL.search(text):
            return self._recall(text)
        names = self.registry.find(text)
        if (
            names
            and u.intent not in ("add", "remove", "item_detail")
            and _ASKS_IF_SAFE.search(text)
        ):
            return self._check_medicines(session, names)
        if u.intent == "unknown" and finder.named_ingredients(text.lower(), get_guide()):
            if extra := self._outside(session, text):
                return f"I didn't find that in the {self.catalog.data.plan_year} catalog.{extra}"
        if u.intent == "unknown" and use_model and self.fallback and session.llm_available:
            try:
                u = self.fallback(text)
            except Exception as e:
                # Don't make the member wait for a failing model on every message.
                logger.warning(f"Sales agent: language model unavailable, using rules only: {e}")
                session.llm_available = False
        return self._dispatch(session, u)

    def _dispatch(self, session: SalesSession, u: Understanding) -> str:
        if u.intent != "complete" and session.status == "confirming":
            session.status = "shopping"
        if u.allowance_cents is not None:
            session.allowance_cents = u.allowance_cents
        session.exclude_part_b_d |= u.exclude_part_b_d
        session.exclude_dual_purpose |= u.exclude_dual_purpose
        return getattr(self, f"_on_{u.intent}")(session, u)

    # --- allergies, medicines and flying ----------------------------------------------

    def safety(self, session: SalesSession, extra: dict[str, int] | None = None):
        """Safety check of the cart, optionally with items about to be added."""
        cart = {**session.cart, **(extra or {})}
        with tracing.span("cart_safety", "tool", {"cart": cart}) as step:
            step.output = result = guard.check_cart(cart, session.profile, self.registry)
        return result

    def _learn(self, session: SalesSession, update: ProfileUpdate) -> str:
        """Store what the member said, re-check the cart and confirm it back to them."""
        profile, parts = session.profile, []
        was_pilot = profile.is_pilot
        apply(profile, update)
        session.profile_skipped |= update.skipped
        if update.used_before == [] and session.last_results:
            recent = self.registry.contents(session.last_results[0]).names
            profile.used_before = list(dict.fromkeys([*profile.used_before, *recent]))
            update = update.model_copy(update={"used_before": recent})

        if update.allergies is not None or update.allergy_classes:
            told = [*(profile.allergies or []), *(c.upper() for c in profile.allergy_classes)]
            parts.append(
                f"I've noted your allergies: **{', '.join(told)}**. I'll leave out items that "
                "contain them." if told else "Noted: no allergies."
            )  # fmt: skip
        if update.medications is not None or update.unrecognized_medications:
            told = [*(profile.medications or []), *profile.unrecognized_medications]
            parts.append(
                f"I've noted what you take: **{', '.join(told)}**."
                if told
                else "Noted: no other medicines."
            )
            if profile.unrecognized_medications:
                parts.append(
                    f"I can't check how {', '.join(profile.unrecognized_medications)} mixes with "
                    'other medicines. Ask your pharmacist: "Can I safely take this with '
                    "everything else I'm using?\""
                )
        if update.conditions:
            parts.append(f"I've noted: **{', '.join(profile.conditions)}**.")
        if update.is_pilot and not was_pilot:
            questions = "\n".join(f"- {q}" for q in faa.SELF_CHECK)
            parts.append(
                "You mentioned flying, so I'll check each medicine against the FAA guide. If "
                "you're only a passenger, say *I'm a passenger*.\n\n**Before you fly, ask "
                f"yourself (14 CFR 61.53):**\n\n{questions}\n\nIf any answer is yes, don't fly."
            )
        elif update.is_pilot is False and was_pilot:
            parts.append(PILOT_OFF)
        if update.used_before:
            parts.append(
                f"Noted: you've used **{', '.join(update.used_before)}** before with no side "
                "effects."
            )
        if update.plan == "Aetna_Better_Health_OTC":
            parts.append(
                "I'll check items against the **Aetna Better Health** list. Aetna requires a "
                "prescription for every OTC product. The items and prices here are from the "
                "HealthSpring booklet."
            )
        elif update.plan:
            parts.append("I'll check your order against the HealthSpring benefit.")
        parts.append(self._recheck_cart(session))
        if update.is_pilot and not was_pilot and session.cart:
            parts.append(self._fly_note(session, list(session.cart)))
        if update.approved:
            parts.append(self._approve(session))
        elif update.refill:
            parts.append(self._approve(session, refill=True))
        return "\n\n".join(p for p in parts if p)

    def _recheck_cart(self, session: SalesSession) -> str:
        """Take out items that match an allergy the member has just mentioned."""
        removed = []
        for number in list(session.cart):
            alone = guard.check_cart({number: 1}, session.profile, self.registry)
            if alone.allergy_conflicts:
                del session.cart[number]
                removed += alone.allergy_conflicts
        return f"**Removed from your cart:** {'; '.join(removed)}." if removed else ""

    def _approve(self, session: SalesSession, refill: bool = False) -> str:
        profile = session.profile
        keys = self.safety(session, session.held).conflict_keys
        if refill:  # only covers a medicine they already take, never two different products
            mine = {self.registry.ingredients[m].base for m in profile.medications or []}
            keys = [k for k in keys if k.removeprefix("duplicate:") in mine]
        if not keys:
            return "Thanks. There's nothing waiting for approval."
        profile.provider_approved = list(dict.fromkeys([*profile.provider_approved, *keys]))
        held, session.held = session.held, {}
        noted = (
            "Thanks. I've noted that this replaces what you already take. Don't use both."
            if refill
            else "Thanks. I've noted that your doctor or pharmacist approved using these together."
        )
        added = self._on_add(session, Understanding(intent="add", items=held)) if held else ""
        return f"{noted}\n\n{added}".strip()

    def _check_medicines(self, session: SalesSession, names: list[str]) -> str:
        """Answer "can I take A with B?" or "can I fly after A?" with facts, not advice."""
        profile = session.profile
        result = guard.check_cart({}, profile, self.registry, asking_about=names)
        parts = [f"**{c[0].upper()}{c[1:]}.**" for c in result.allergy_conflicts] + result.warnings
        if profile.is_pilot:
            asked = profile.model_copy(
                update={"medications": [*(profile.medications or []), *names]}
            )
            block = faa.do_not_fly_block([], asked, self.registry)
            parts.append(block.replace(" (you take this)", "") if block else "")
            for name in names:
                r = faa.check_ingredient(self.registry.ingredients[name], profile.used_before)
                if r.faa_status != "NO_GO":
                    parts.append(f"**{name}:** {r.rationale}")
        found = "\n\n".join(p for p in parts if p) or "I found no shared ingredients."
        return (
            f"{found}\n\nI can't give medical advice or a dose. Follow the Drug Facts label and "
            'ask your pharmacist: "Can I safely take this with everything else I\'m using?"'
        )

    def _recall(self, text: str) -> str:
        """What the FDA supplement list we hold says. It has no other kind of product in it."""
        updates = get_updates()
        if updates is None:
            return "I don't have the FDA's list. Please check fda.gov or ask your pharmacist."
        if notice := warned(text):
            return (
                f"**The FDA published a recall or warning for a product with that name on "
                f"{notice.date}.** Please stop using it and read the notice: {notice.url}"
            )
        return (
            f"I didn't find that product in the FDA's supplement recalls and warnings, read on "
            f"{updates.read_on}. **That doesn't prove it is safe.** The list I hold covers "
            "supplements only, so please check fda.gov/safety/recalls for medicines and devices."
        )

    def _outside(self, session: SalesSession, query: str) -> str:
        """Checked supplements for a need the catalog can't meet. They are never in the cart."""
        if session.for_child:
            return ""
        about = describe(session.profile)
        found = finder.find(query, about, use_model=False, limit=3)
        limit = session.last_filters.get("max_price_cents")
        rows = [
            q for o in found.offers
            if (q := get_products().get(o.sku)) and (limit is None or q.price_cents <= limit)
        ]  # fmt: skip
        if found.status != "ok" or not found.sources:
            return ""
        if not rows:
            held = [f'- **{h.name}**. {h.why} NIH: "{h.quote}"' for h in found.held]
            lead = "\n\nOn supplements, which your allowance doesn't cover:\n\n"
            return lead + "\n".join(held) if held else ""
        lines = "\n".join(f"- {q.name}, {q.size}: {q.price} ({q.sku})" for q in rows)
        ask = "" if about else f" {finder.ASK_FIRST}"
        return (
            "\n\nThe supplement list has these. **Your OTC allowance doesn't cover them**, "
            f"and I can't add them to this order:\n\n{lines}\n\nSee the Supplement Finder for "
            f"what NIH says about them.{ask}"
        )

    def _daily_limits(self, session: SalesSession) -> list[str]:
        """Vitamins and minerals in the cart that go over an adult daily limit."""
        found = basket.check(session.cart).problems if session.cart else []
        return [p.text for p in found if p.kind in ("limit", "not_sold")]

    def _fly_note(self, session: SalesSession, numbers: list[str]) -> str:
        """DO NOT FLY block, plus a ground trial line for items that are not NO GO."""
        if not session.profile.is_pilot:
            return ""
        parts = [faa.do_not_fly_block(numbers, session.profile, self.registry)]
        for n in numbers:
            contents = self.registry.contents(n)
            r = faa.check_contents(contents, session.profile.used_before)
            if r.faa_status in ("GO", "CONDITIONAL_GROUND_TRIAL"):
                parts.append(f"✈ **#{n}:** {r.rationale}")
        return "\n\n".join(p for p in parts if p)

    # --- safety and service -----------------------------------------------------------

    def _on_emergency(self, session: SalesSession, u: Understanding) -> str:
        session.escalated = True
        return (
            "**This may be an emergency. Call 911 now.** If you are thinking about hurting "
            "yourself, call or text **988**. For a possible poisoning or overdose, call Poison "
            "Control at **1-800-222-1222**.\n\nI can't help with emergencies."
        )

    def _on_medical_question(self, session: SalesSession, u: Understanding) -> str:
        return (
            "I can't give medical advice, including whether an item is safe for you or how much "
            "to take. Please ask your doctor or pharmacist, and read the product label.\n\n"
            "I can show you items, sizes and prices. What would you like to look at?"
        )

    def _contact(self) -> str:
        d = self.catalog.data
        return f"**{d.phone}** (TTY {d.tty}), {d.hours}"

    def _on_human(self, session: SalesSession, u: Understanding) -> str:
        session.escalated = True
        return (
            f"You can reach the {self.catalog.data.brand} customer care team at "
            f"{self._contact()}. I can't transfer you from here, but your cart will stay open."
        )

    def _on_greeting(self, session: SalesSession, u: Understanding) -> str:
        return "Happy to help. What are you shopping for today?"

    def _on_unknown(self, session: SalesSession, u: Understanding) -> str:
        return (
            "I'm not sure what you need. Tell me the problem (for example *heartburn* or *dry "
            "eyes*), an item number, or ask about delivery, stores or your allowance. To talk to "
            f"a person, call {self._contact()}."
        )

    def _on_policy(self, session: SalesSession, u: Understanding) -> str:
        facts = self.catalog.facts_for(u.topic)
        if not facts:
            return self._on_unknown(session, u)
        lines = [f"- {f.quote} *(catalog page {f.page})*" for f in facts]
        answer = "Here is what the catalog says:\n\n" + "\n".join(lines)
        if u.topic in ("rollover", "allowance"):
            end = quarter_end(self.today())
            answer += f"\n\nThe current quarter ends on **{end:%B} {end.day}, {end.year}**."
        if u.topic in ("allowance", "balance") and session.allowance_cents is None:
            answer += (
                "\n\nI can't see your account. If you tell me your balance (for example *my "
                "allowance is $75*), I'll keep track of it as you shop."
            )
        return answer

    # --- finding products -------------------------------------------------------------

    def _flags(self, products: list[Product]) -> str:
        notes = []
        if any(p.part_b_d for p in products):
            notes.append(
                "\\* May be covered under Medicare Part B or Part D. If you can get it that way, "
                "you may not buy it with your OTC benefit."
            )
        if any(p.dual_purpose for p in products):
            notes.append(
                "‡ Dual-purpose item. Your doctor must recommend it for a diagnosed condition."
            )
        return "\n\n" + "\n\n".join(notes) if notes else ""

    @staticmethod
    def _line(p: Product) -> str:
        marks = ("\\*" if p.part_b_d else "") + ("‡" if p.dual_purpose else "")
        return f"**#{p.item_number}** {p.label}{marks}: **{p.price}**"

    def _on_search(self, session: SalesSession, u: Understanding) -> str:
        refining = not u.query and bool(session.last_query)
        if not u.query and not refining:
            return "What kind of item are you looking for?"
        if not refining:
            session.last_query = u.query
            session.last_filters = {}
        if u.max_price_cents is not None:
            session.last_filters["max_price_cents"] = u.max_price_cents
        if u.label_filter:
            session.last_filters["name_contains"] = u.label_filter
        session.shown = 0
        return self._show_page(session)

    def _on_more(self, session: SalesSession, u: Understanding) -> str:
        if not session.last_query:
            return "What kind of item are you looking for?"
        return self._show_page(session)

    def _show_page(self, session: SalesSession) -> str:
        filters = SearchFilters(
            max_price_cents=session.last_filters.get("max_price_cents"),
            name_contains=tuple(session.last_filters.get("name_contains", ())),
            exclude_part_b_d=session.exclude_part_b_d,
            exclude_dual_purpose=session.exclude_dual_purpose,
        )
        found = self.catalog.search(session.last_query, filters, limit=None)
        # A children's strength is only offered when the shopper says it is for a child.
        childrens = 0
        if not session.for_child and "child" not in filters.name_contains:
            everyone = [p for p in found if not p.for_children]
            childrens, found = len(found) - len(everyone), everyone
        safe = [
            p
            for p in found
            if not guard.check_cart(
                {p.item_number: 1}, session.profile, self.registry
            ).allergy_conflicts
        ]
        if session.profile.is_pilot:  # medicines the FAA lists as NO GO go last
            safe.sort(key=lambda p: "NO GO" in self._fly_tag(session, p))
        hidden = len(found) - len(safe)
        found = safe
        page = found[session.shown : session.shown + PAGE_SIZE]
        if not page:
            if session.shown:
                return "That's everything I found. Try different words, or ask to see your cart."
            if filters.name_contains:
                return (
                    "I didn't find an item the catalog labels for that need. I don't want to guess "
                    "about safety, so please ask your pharmacist or call "
                    f"{self._contact()}."
                )
            if hidden:
                return "Every match contains something you're allergic to. Ask your pharmacist."
            limit = filters.max_price_cents
            price = f" at {format_cents(limit)} or less" if limit is not None else ""
            return (
                f"I didn't find a match{price}. Try different words or a higher price limit."
                + self._outside(session, session.last_query)
            )
        session.shown += len(page)
        session.last_results = [p.item_number for p in page]
        lines = "\n".join(
            f"{n}. {self._line(p)}{self._fly_tag(session, p)}" for n, p in enumerate(page, 1)
        )
        notes = self._flags(page)
        if hidden and session.shown == len(page):
            count = f"{hidden} item{'s' if hidden > 1 else ''}"
            notes += f"\n\nI left out {count} because of your allergies."
        if childrens and session.shown == len(page):
            notes += "\n\nI left out children's items. Shopping for a child? Say *for a child*."
        if session.profile.is_pilot:
            block = faa.do_not_fly_block(
                session.last_results,
                session.profile.model_copy(update={"medications": []}),
                self.registry,
            )
            notes += f"\n\n{block}" if block else ""
        left = len(found) - session.shown
        more = f" Say *show more* for {left} more." if left else ""
        return (
            f"Here is what I found:\n\n{lines}{notes}\n\n"
            f"Say *add* and the item number to put one in your cart.{more}"
        )

    def _fly_tag(self, session: SalesSession, p: Product) -> str:
        if not session.profile.is_pilot:
            return ""
        contents = self.registry.contents(p.item_number)
        r = faa.check_contents(contents, session.profile.used_before)
        if r.faa_status == "CONDITIONAL_GROUND_TRIAL" and r.clearance_required:
            return " (✈ ask your AME)"
        tags = {
            "GO": " (✈ GO)",
            "CONDITIONAL_GROUND_TRIAL": f" (✈ GO after a {r.wait_time_hours}-hour ground trial)",
            "NO_GO": " (⛔ NO GO)",
        }
        return tags.get(r.faa_status, "")

    def _on_item_detail(self, session: SalesSession, u: Understanding) -> str:
        found = [p for n in u.items if (p := self.catalog.get(n))]
        missing = [n for n in u.items if not self.catalog.get(n)]
        parts = []
        if found:
            session.last_results = [p.item_number for p in found]
            for p in found:
                contents = self.registry.contents(p.item_number)
                active = f"\n\nActive ingredients: {contents.text}"
                if contents.basis == "inferred":
                    active += " (not printed in the booklet, so check the label)"
                shown = active if contents.basis != "none" else ""
                parts.append(f"{self._line(p)}\n\nSection: {p.category}, page {p.page}.{shown}")
            parts[-1] += self._flags(found)
            numbers = {p.item_number: 1 for p in found}
            conflicts = guard.check_cart(numbers, session.profile, self.registry).allergy_conflicts
            parts += [f"**Allergy warning:** {c}." for c in conflicts]
            parts.append(self._fly_note(session, list(numbers)))
            if session.profile.plan == "Aetna_Better_Health_OTC":
                parts.append(self._insurance_lines(session, numbers))
            parts.append("Say *add it* to put it in your cart." if len(found) == 1 else "")
        if missing:
            parts.append(self._not_found(missing))
        return "\n\n".join(p for p in parts if p)

    def _not_found(self, numbers: list[str]) -> str:
        listed = ", ".join(numbers)
        return f"I can't find item {listed} in the {self.catalog.data.plan_year} catalog."

    # --- cart -------------------------------------------------------------------------

    def _resolve(self, session: SalesSession, u: Understanding) -> dict[str, int]:
        if u.items:
            return u.items
        if u.position is not None and u.position < len(session.last_results):
            return {session.last_results[u.position]: u.quantity}
        return {}

    def _on_add(self, session: SalesSession, u: Understanding) -> str:
        wanted = self._resolve(session, u)
        if not wanted:
            return "Which item would you like? Please give me the item number."
        added: list[Product] = []
        notes: list[str] = []
        cautions: list[str] = []
        session.held = {}
        for number, quantity in wanted.items():
            product = self.catalog.get(number)
            total = session.cart.get(number, 0) + quantity
            if product is None:
                notes.append(self._not_found([number]))
            elif not 1 <= total <= MAX_QUANTITY:
                notes.append(f"I can add 1 to {MAX_QUANTITY} of item {number}.")
            elif problem := self._why_not(session, number, quantity):
                notes.append(problem)
            else:
                session.cart[number] = total
                added.append(product)
                notes.append(f"Added {quantity} × {self._line(product)}")
                alone = guard.check_cart({number: 1}, session.profile, self.registry)
                cautions += [w for w in alone.warnings if w not in cautions]
        answer = "\n\n".join(notes) + self._flags(added)
        if added:
            for extra in (*cautions, self._fly_note(session, [p.item_number for p in added])):
                answer += f"\n\n{extra}" if extra else ""
            answer += "\n\n" + self._balance_line(session)
            answer += self._suggest(session, added[-1])
        return answer

    def _why_not(self, session: SalesSession, number: str, quantity: int) -> str:
        """Why an item can't go in the cart, or "" if it can."""
        product = self.catalog.get(number)
        name = f"#{number} {product.name if product else ''}"
        now = self.safety(session)
        result = self.safety(session, {number: 1})
        conflicts = [c for c in result.allergy_conflicts if c not in now.allergy_conflicts]
        if conflicts:
            return (
                f"**I didn't add {name}.** Allergy warning: {'; '.join(conflicts)}. Ask your "
                "pharmacist for something you can use."
            )
        new = set(result.conflict_keys) - set(now.conflict_keys)
        new -= set(session.profile.provider_approved)
        over_limit = result.apap_limit_exceeded and not now.apap_limit_exceeded
        if not new and not over_limit:
            return ""
        reasons = [w for w in result.warnings if w not in now.warnings]
        listed = "\n".join(f"- {w}" for w in reasons)
        if over_limit:
            return f"**I didn't add {name}.**\n\n{listed}\n\nPlease choose one or the other."
        session.held[number] = quantity
        return (
            f"**I haven't added {name} yet.**\n\n{listed}\n\nIf a doctor or pharmacist told you to "
            "use these together, say *my doctor approved it*. If this replaces a medicine you "
            "already take, say *it's a refill*. Otherwise, please don't combine them."
        )

    def _balance_line(self, session: SalesSession) -> str:
        total = self.cart_total(session)
        if session.profile.plan == "Aetna_Better_Health_OTC":
            return (
                f"At HealthSpring booklet prices this comes to "
                f"**{format_cents(total.subtotal_cents)}**. Your Aetna cost may differ."
            )
        line = f"Your cart total is **{format_cents(total.subtotal_cents)}** before tax."
        if total.remaining_cents is None:
            return line + " Tell me your allowance and I'll track what's left."
        if total.remaining_cents < 0:
            over = format_cents(-total.remaining_cents)
            return (
                f"{line} That is **{over} over** your allowance. You can remove an item, or pay "
                "the difference with Mastercard, Visa, Discover or American Express."
            )
        return f"{line} You have **{format_cents(total.remaining_cents)}** left this quarter."

    def _suggest(self, session: SalesSession, product: Product) -> str:
        """One related item that fits the remaining allowance, offered once."""
        remaining = self.cart_total(session).remaining_cents
        related = PAIRINGS.get(product.category)
        if remaining is None or related is None or related in session.offered:
            return ""
        filters = SearchFilters(remaining, exclude_part_b_d=True, exclude_dual_purpose=True)
        options = [
            p
            for p in self.catalog.search(related, filters)
            if p.item_number not in session.cart and not p.for_children
        ]
        if not options:
            return ""
        session.offered.append(related)
        pick = options[0]
        session.last_results = [pick.item_number]
        return (
            f"\n\nSome members also look at {self._line(pick)}. Say *add it* if you'd like one, or "
            "keep shopping."
        )

    def _on_remove(self, session: SalesSession, u: Understanding) -> str:
        targets = u.items or ({list(session.cart)[-1]: 1} if session.cart else {})
        removed = [n for n in targets if session.cart.pop(n, None)]
        if not removed:
            return "That item isn't in your cart."
        return f"Removed item {', '.join(removed)}.\n\n{self._balance_line(session)}"

    def _on_set_allowance(self, session: SalesSession, u: Understanding) -> str:
        amount = format_cents(session.allowance_cents or 0)
        end = quarter_end(self.today())
        return (
            f"Thanks. I'll track your order against **{amount}**. Unused amounts don't roll over, "
            f"and this quarter ends on {end:%B} {end.day}. What are you shopping for?"
        )

    def _on_view_cart(self, session: SalesSession, u: Understanding) -> str:
        if not session.cart:
            return "Your cart is empty. What are you shopping for?"
        return f"{self._cart_lines(session)}\n\nSay *check out* when you're ready."

    def _cart_lines(self, session: SalesSession) -> str:
        total = self.cart_total(session)
        lines = "\n".join(
            f"- {ln.quantity} × {self._line(ln.product)} = {format_cents(ln.total_cents)}"
            for ln in total.lines
        )
        flags = self._flags([ln.product for ln in total.lines])
        return f"Your cart:\n\n{lines}{flags}\n\n{self._balance_line(session)}"

    def _on_checkout(self, session: SalesSession, u: Understanding) -> str:
        if not session.cart:
            return "Your cart is empty. What are you shopping for?"
        medicine = any(self.registry.contents(n).basis != "none" for n in session.cart)
        if medicine and not session.profile.complete and not session.profile_skipped:
            session.awaiting_profile = True
            return (
                "Before you check out, I need two answers to check your order:\n\n"
                "1. Are you **allergic** to any medicine or ingredient?\n"
                "2. Which **medicines** do you already take, including prescriptions?\n\n"
                "For example: *I'm allergic to aspirin and I take ibuprofen*. If neither applies, "
                "say *none*. To go on without this check, say *skip*."
            )
        result = self.safety(session)
        if not result.passed:
            return self._blocked(session, result)
        session.held = {}
        audit = self._audit(session, result) if medicine else ""
        session.status = "confirming"
        products = [ln.product for ln in self.cart_total(session).lines]
        confirm = ""
        if any(p.part_b_d for p in products):
            confirm += "\n- You can't get the items marked \\* under Medicare Part B or Part D."
        if any(p.dual_purpose for p in products):
            confirm += "\n- Your doctor recommended the items marked ‡ for a diagnosed condition."
        if confirm:
            confirm = f"\n\nBy completing, you confirm that:\n{confirm}"
        rules = (
            self._insurance_lines(session, session.cart)
            if session.profile.plan == "Aetna_Better_Health_OTC"
            else "You may place one delivery order per quarter, and items can't be returned or "
            f"exchanged.{confirm}"
        )
        return (
            f"{self._cart_lines(session)}{audit}\n\n{rules}\n\n"
            "Type **COMPLETE TRANSACTION** to finish, or keep shopping."
        )

    def _blocked(self, session: SalesSession, result: SafetyCheckResult) -> str:
        problems = [f"Allergy: {c}." for c in result.allergy_conflicts] + result.warnings
        listed = "\n".join(f"- {p}" for p in problems)
        ways = "Remove an item (for example *remove 1004*)"
        if not (result.allergy_conflicts or result.apap_limit_exceeded):
            ways += (
                ", say *my doctor approved it* if a doctor or pharmacist told you to use both, or "
                "say *it's a refill* if it replaces what you already take"
            )
        return f"**I can't check out yet. The safety check found:**\n\n{listed}\n\n{ways}."

    def _audit(self, session: SalesSession, result: SafetyCheckResult) -> str:
        profile = session.profile
        if profile.complete:
            lines = [
                "Nothing here matches the allergies you told me about."
                if profile.allergies or profile.allergy_classes
                else "You told me you have no allergies."
            ]
            if result.conflict_keys:
                lines.append("You said using these together, or replacing one, is approved.")
            else:
                lines.append("No active ingredient appears twice.")
        else:
            lines = ["**Allergies and medicines were not checked** because you skipped them."]
        lines += result.warnings
        lines += [f"{w} Ask your pharmacist first." for w in self._daily_limits(session)]
        text = "\n\n**Safety check**\n\n" + "\n".join(f"- {ln}" for ln in lines)
        fly = self._fly_note(session, list(session.cart))
        return f"{text}\n\n{fly}" if fly else text

    def _insurance_lines(self, session: SalesSession, items: dict[str, int]) -> str:
        apap = guard.check_cart(items, session.profile, self.registry).apap_limit_exceeded
        r = insurance.verify_for(
            items, session.profile, self.registry, session.allowance_cents, apap
        )
        lines = [f"**Over the limit.** {v}" for v in r.qll_violations] + r.notes
        return "**Aetna Better Health check**\n\n" + "\n".join(f"- {ln}" for ln in lines)

    def _on_complete(self, session: SalesSession, u: Understanding) -> str:
        if not session.cart:
            return "Your cart is empty, so there's nothing to complete."
        if session.status != "confirming":
            return self._on_checkout(session, u)  # rules must be shown before completing
        session.status = "completed"
        d = self.catalog.data
        if session.profile.plan == "Aetna_Better_Health_OTC":
            return (
                "Your list is ready. **It is not an order.** Take it to your doctor for a "
                "prescription, then to a pharmacy that takes Aetna Better Health."
            )
        return (
            f"Your order list is ready. Total: "
            f"**{format_cents(self.cart_total(session).subtotal_cents)}** before tax.\n\n"
            f"**It has not been sent to {d.brand} yet.** To place it, enter the items at "
            f"{d.website}, call {self._contact()}, or mail an order form to {d.mail_address}. You "
            "can download the order list as a PDF."
        )

    def _on_cancel(self, session: SalesSession, u: Understanding) -> str:
        session.cart.clear()
        session.status = "cancelled"
        return "I've cancelled this order and emptied your cart. Nothing was sent or charged."
