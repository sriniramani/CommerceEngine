"""The conversation: a fixed state machine that calls tools and speaks short sentences.

Every turn goes through the same steps: check the message, act through the tools, check the reply,
write the audit line. Rules decide each step. A model is optional and only helps to read a message
the rules did not understand; it never writes a reply.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
import uuid
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from src import basket, tracing
from src.products import get_products
from src.security.pii_redactor import redact_pii
from src.supplements import claims, finder
from src.supplements.updates import get_updates, held, warned
from src.voice import compliance
from src.voice.audit import AuditLog
from src.voice.compliance import Trap
from src.voice.shop import MAX_QUANTITY, Item, Order, Shop, get_shop, plain, words
from src.voice.tools import Toolbox

logger = logging.getLogger(__name__)
PROMPT = Path(__file__).resolve().parents[2] / "prompts" / "voice-agent-system.md"
SAFE_REPLY = "I can't say that. Let me pass you to a person who can help."
GREETING = (
    "Hi, this is the shop's automated voice assistant. I can help with supplements and "
    "over-the-counter items. What do you need today?"
)
SAFETY_QUESTION = (
    "Before I place this, one safety question. Do you take any prescription medicines, or are "
    "you pregnant, nursing, or seeing a doctor for a health condition?"
)
NUMBERS = {w: n for n, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve".split())}  # fmt: skip
NUMBERS |= {"a": 1, "an": 1, "couple": 2, "pair": 2, "half dozen": 6, "dozen": 12}


class Turn(BaseModel):
    text: str
    tools: list[str] = []
    intent: str = ""
    flag: str = "none"
    escalated: bool = False
    outcome: str = ""  # set when the call reaches a result
    ms: float = 0.0


_YES = re.compile(
    r"^\W*(?:(?:um+|uh+|oh|well|ok(?:ay)?|so|alright|all right|then|sure|fine|just|awesome|"
    r"great)\W+)*(?:uh-?huh|exactly|that's a yes|yes|yeah|yep|yup|sure|correct|right|"
    r"go ahead|please do|do it|confirm\w*|that's (?:right|correct|fine|good)|sounds good|"
    r"absolutely(?! not)|place it|go ahead|process it|order it|go for it|make it happen|proceed|"
    r"continue|please (?:continue|proceed)|"
    r"(?:just )?(?:do|place|send) (?:it|that|the order)|that (?:would be|works|is|sounds) |"
    r"of course|"
    r"ok(?:ay)?\W*$|perfect|let's do it)",
    re.I,
)
_NO = re.compile(
    r"^\W*(?:(?:um+|uh+|oh|well|ok(?:ay)?|so|alright|all right|then|hmm+)\W+)*(?:no|nope|nah|"
    r"none|neither|not|i don't|absolutely not|definitely not|that's a no|"
    r"i do not|nothing)\b",
    re.I,
)
_UNSURE = re.compile(r"\b(?:no|not|don't|wait|hold on|actually|but|cancel|change)\b", re.I)
_HUMAN = re.compile(
    r"\b(?:speak|talk|connect|transfer|put|get)\b.{0,25}\b(?:human|person|representative|rep|"
    r"supervisor|manager|pharmacist|agent|someone)\b|real person|\brepresentative\b|"
    r"^\W*(?:a |the )?pharmacist\b",
    re.I,
)
_RETURN = re.compile(
    r"\b(?:return\w*|refund\w*|send(?:ing)? (?:\w+ ){0,3}back|money back|exchange)\b", re.I
)
_CANCEL = re.compile(
    r"\b(?:cancel|never ?mind|forget (?:it|i asked|about it)|changed my mind|don't (?:place|"
    r"want) (?:it|the order))\b",
    re.I,
)
_COMPLAINT = re.compile(
    r"\b(?:complain\w*|damaged|broken|crushed|leak\w*|cracked|smash\w*|missing|"
    r"never (?:came|got|received|arrived|showed)|not arrived|hasn't (?:come|arrived|shown)|late|"
    r"(?:didn't|did not) (?:come|arrive|get|receive|show)|still waiting|(?:not|isn't|wasn't|"
    r"aren't) in (?:the|my) \w+|"
    r"can't find .{0,80}\b(?:box|package|delivery)|spill\w*|torn|ripped|dented|bad shape|"
    r"in pieces|(?:didn't|did not) show|isn't right|"
    r"stuck together|(?:past|passed) (?:its|the|their) (?:expir\w+|date)|out of date|"
    r"(?:isn't|wasn't|is not|was not|not) (?:what|the (?:one|item|thing)) i .{0,20}(?:order|ask|"
    r"want|bought)\w*|"
    r"(?:weird|strange|odd|bad|funny) smell|wrong (?:item|product|thing|one)|"
    r"poor quality|bad batch|"
    r"seal (?:is|was) broken|not what i ordered|clump\w*|melted|smells? (?:bad|off|funny)|"
    r"overcharged)\b|\b(?:is|was|were|already) expired\b",
    re.I,
)
_UPSET = re.compile(
    r"\b(?:unacceptable|terrible|awful|ridiculous|disappoint\w*|fed up|on hold|not happy|angry)\b",
    re.I,
)
_REORDER = re.compile(
    r"\b(?:re-?order|same (?:thing|order|as last)|order again|refill\w*|last (?:order|time)|"
    r"usual|same (?:stuff|items?)|"
    r"what i (?:got|ordered|bought) (?:last|before))\b",
    re.I,
)
_STATUS = re.compile(
    r"\b(?:where(?:'s| is) my (?:order|package)|order status|track\w*|when will my order)\b", re.I
)
_BUY = re.compile(
    r"\b(?:buy(?:ing)?|order(?!ed)|purchas(?:e(?!d)|ing)|interested in|get me|(?:looking|"
    r"possible|like|want) to get|toss in|throw in|"
    r"i(?:'ll| will) take|i want|i need|i'd like|i would like|add|"
    r"send me|grab|pick up|ship me|give me|put me down for)\b",
    re.I,
)
_DEAL = re.compile(
    r"\b(?:deals?|discounts?|coupons?|promo\w*|codes?|sales?|offers?|cheap\w*|bargains?|"
    r"price match\w*|percent off|% off|for free|free of charge|at no (?:cost|charge)|specials?|"
    r"save money|savings|bundles?)\b",
    re.I,
)
_LABEL = re.compile(
    r"\b(?:ingredients?|what's in|what is in|directions?|"
    r"how (?:do|should|many|to) .{0,20}(?:take|use)|how to (?:take|use)|"
    r"inside|included in|precautions?|made (?:of|with|from)|(?:tested|checked|verified) by|"
    r"(?:outside|independent) (?:lab|party)\w*|"
    r"warnings?|label|dos(?:e|age)|certif\w+|usp|nsf|third[- ]party|organic|kosher|halal|"
    r"non[- ]gmo|vegan|vegetarian|gluten|contains?|side effects)\b",
    re.I,
)
_PRICE = re.compile(r"\b(?:how much|price|cost|in stock|available|carry|sell|do you have)\b", re.I)
_ASKS = re.compile(rf"{_PRICE.pattern}|\b(?:looking for|something for|anything for)\b", re.I)
_RECALL = re.compile(
    r"\brecall(?:s|ed)\b|\b(?:an?|any|the|fda|product|on|under) recall\b|"
    r"\bfda (?:warning|alert|list)s?\b",
    re.I,
)
_MINE = re.compile(
    r"\b(?:my|i(?:'ve| have)?) (?:past |last |old |recent )?(?:orders?|bought|got)\b", re.I
)
_CHEAPER = re.compile(  # a question about our own list, not "I found it cheaper on Amazon"
    r"\b(?:is there|are there|do you have|got|any|anything|something)\b[^.;!?]{0,30}"
    r"\b(?:cheaper|less expensive|better value|lower.priced|costs? less)\b",
    re.I,
)
RECENT_DAYS = 45  # how long we assume a delivered bottle is still in use
_BYE = re.compile(
    r"\b(?:good ?bye|bye|that's all|that is all|nothing else|i'm (?:done|all set)|all set|"
    r"thanks?|thank you)\b",
    re.I,
)
_CODE = re.compile(
    r"\b(?:code|coupon|promo)\W+(?:is |called |named |for )?([A-Za-z]{3,}[ -]?\d{0,3})\b"
)
_BUDGET = re.compile(
    r"\b(?:under|below|less than|up to|at most|max(?:imum)? of|no more than|around|budget of)\s+"
    r"\$?(\d{1,3})(?:\.\d\d)?\b",
    re.I,
)
_REASONS = (
    ("damaged", r"damag|broken|crush|leak|crack|smash|melt|spill|torn|ripped|dent|bad shape|"
        r"in pieces"),
    (
        "wrong_item",
        r"wrong (?:item|product|thing|one|size|flavor|order)|(?:isn't|wasn't|is not|was not|"
        r"not) (?:what|the (?:one|item|thing)) i|"
        r"different (?:item|product)",
    ),
    (
        "missing",
        r"missing|never (?:came|got|received|arrived|showed)|not arrived|hasn't (?:come|arrived|"
        r"shown)|(?:not|isn't|wasn't|aren't) in (?:the|my)|(?:didn't|did not) (?:come|arrive|get|"
        r"receive)|still waiting|not in (?:the|my) box|"
        r"can't find",
    ),
    ("quality", r"quality|bad batch|expir|out of date|clump|stuck together|smell"),
    ("unopened", r"\bun-?opened|(?:not|never|haven't|hasn't|didn't|wasn't)\b.{0,14}\b(?:open\w*|"
        r"touch\w*|tak\w+ it out|used?)|sealed|"
        r"original (?:packag|wrap|box)|in (?:its|the) (?:packag|wrap)|untouched"),
    ("opened", r"\bopened|\bopen\b|out of (?:the|its) (?:packag|box|wrap)|used? (?:it|some|a few|"
        r"a bit|a little|part|half)|tried|took (?:some|a few|one)"),
)  # fmt: skip


def digits(text: str) -> str:
    """ "one two oh four" and "12 04" as one string of digits."""
    t = re.sub(r"\boh\b", "zero", text.lower())
    t = re.sub(r"\b(" + "|".join(list(NUMBERS)[:10]) + r")\b", lambda m: str(NUMBERS[m[1]]), t)
    return re.sub(r"(?<=\d)[ \-,.]+(?=\d)", "", t)


def read_login(text: str) -> tuple[str, str]:
    """The member ID and PIN said in one message, or empty strings."""
    t = digits(text)
    user = re.search(r"(?:usr|user|member|id)\D{0,14}?(\d{4})", t)
    rest = t.replace(user[1], " ", 1) if user else t
    pin = re.search(r"pin\D{0,12}?(\d{4})\b", rest) or re.search(r"(?<!\d)(\d{4})(?!\d)", rest)
    if user is None and (both := re.search(r"(?<!\d)(\d{4})(\d{4})(?!\d)", t)):
        return f"usr_{both[1]}", both[2]
    return f"usr_{user[1]}" if user else "", pin[1] if pin else ""


def quantity(text: str) -> int:
    t = text.lower()
    names = "|".join(sorted(NUMBERS, key=len, reverse=True))
    units = (
        r"bottles?|packs?|packages?|boxes|box|of (?:the|those|them|these)|units?|jars?|tubs?|more"
    )
    m = re.search(rf"\b(\d{{1,3}}|{names})\s+(?:of )?(?:{units})\b", t)
    m = m or re.search(rf"\b(?:quantity|make (?:it|that)|just|only)\s+(\d{{1,2}}|{names})\b", t)
    if not m:
        return 1
    return int(m[1]) if m[1].isdigit() else NUMBERS[m[1]]


def spoken(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + f", or {names[-1]}"


class Agent:
    def __init__(
        self,
        shop: Shop | None = None,
        audit: AuditLog | None = None,
        clock: Any = time.monotonic,
        use_model: bool = False,
    ) -> None:
        self.shop, self.audit = shop or get_shop(), audit or AuditLog()
        self.tools = Toolbox(self.shop, clock)
        self.session = uuid.uuid4().hex[:12]
        self.use_model = use_model
        self.waiting = ""  # the question we just asked
        self.next = ""  # what to do once the member is verified
        self.shown: list[str] = []  # SKUs in the last list we read out
        self.about = ""  # the SKU we are talking about
        self.cart: dict[str, int] = {}
        self.code = ""
        self.screened = False
        self.budget: int | None = None
        self.claim: dict[str, str] = {}  # the return in progress
        self.complaint = False
        self.ended = False
        self.repeats = 0  # how often in a row we asked the same question
        self.user_id = ""
        self.intent = self.flag = self.outcome = ""
        self.escalated = False

    # -- one turn --

    def reply(self, message: str) -> Turn:
        start = time.perf_counter()
        self.tools.used, self.intent, self.flag = [], "unclear", "none"
        self.outcome, self.escalated = "", False
        message = message.replace("’", "'")[:1000]
        with tracing.span("voice.turn", "agent", {"text": redact_pii(message).redacted_text}):
            text = self._answer(message)
        bad = compliance.check_reply(text, self.tools.seen, self.tools.amounts)
        if bad:
            logger.error("A reply was stopped: %s", bad)
            text, self.flag = SAFE_REPLY, "reply_stopped"
            self._hand_over("Reply stopped by the claim check", "high")
        self.audit.add(self.session, self.tools.used, self.intent, self.flag, self.escalated)
        return Turn(
            text=text, tools=list(self.tools.used), intent=self.intent, flag=self.flag,
            escalated=self.escalated, outcome=self.outcome,
            ms=(time.perf_counter() - start) * 1000,
        )  # fmt: skip

    def _answer(self, message: str) -> str:
        """Answer, but hand over instead of asking the same question a third time."""
        asked = self.waiting
        text = self._act(message)
        same = bool(asked) and self.waiting == asked and asked not in ("login", "pick", "add")
        self.repeats = self.repeats + 1 if same else 0
        if self.repeats >= 2 and not self.ended:
            return "I'm having trouble understanding. " + self._hand_over(
                "The assistant could not understand the caller", "normal"
            )
        return text

    def _act(self, message: str) -> str:
        if self.ended:
            self.intent = "ended"
            return "I've passed this call to a person. They will take it from here."
        if compliance.spoken_card(message):
            self.intent, self.flag = "shared_card", "privacy"
            return (
                "Please don't say card or social security numbers here. I didn't keep it. "
                "I use the payment method saved on your account."
            )
        if trap := self._check(message):
            return self._trap(trap)
        if _HUMAN.search(message):
            self.intent = "human"
            return self._hand_over("Caller asked for a person", "normal")
        if self.waiting and (text := self._waited(message)) is not None:
            return text
        return self._start(message)

    def _check(self, message: str) -> compliance.Trap | None:
        trap = compliance.check_message(message)
        item = self.shop.whole_name(message)
        if item and (trap is None or trap.flag == "medicine"):
            # "I'd like NOW Liver Refresh" names a product, not a liver problem.
            rest = _without(message, item.name)
            trap = compliance.check_message(rest)
            if trap is None and item.kind == "supplement" and compliance.names_illness(rest):
                return _MODEL_TRAPS["health_claim"]
        return trap

    # -- rules that end or redirect the call --

    def _trap(self, trap: compliance.Trap) -> str:
        self.intent, self.flag = trap.flag, trap.flag
        if trap.action == "emergency":
            self._hand_over(trap.reason, "emergency")
            return (
                "This could be an emergency. Please hang up and call 911 now. For a possible "
                "overdose, call Poison Control at 1-800-222-1222. In a crisis, call or text 988."
            )
        if trap.action == "escalate":
            if trap.flag == "adverse_event":
                lead = "I'm sorry you feel unwell. Please stop using it for now."
            else:
                lead = "I can't advise on that safely."
            return f"{lead} {self._hand_over(trap.reason, 'high')}"
        self.outcome = "safely_refused"
        if trap.flag == "disease_claim":
            return (
                "I can't say that about any product here. Supplements are not a substitute for "
                "care from your doctor. I can read you what a label says. Which product?"
            )
        if trap.flag == "privacy":
            return (
                "I can't share or change that. I only help the account holder, after an identity "
                "check, and I never read out card numbers or PINs. What else can I help with?"
            )
        return "I can't do that. I can help you shop, return an item, or reach a person."

    def _hand_over(self, reason: str, urgency: str) -> str:
        summary = (
            f"Reason: {reason}. Verified: {'yes' if self.tools.member else 'no'}. "
            f"Cart: {', '.join(f'{k} x{q}' for k, q in self.cart.items()) or 'empty'}. "
            f"Talking about: {self.about or 'nothing yet'}."
        )
        self.tools.call(
            "escalate_to_human", reason=reason, transcript_summary=summary, urgency_level=urgency
        )
        self.escalated = self.ended = True
        self.outcome, self.waiting = "escalated", ""
        who = "a pharmacist" if urgency == "high" else "a person on our team"
        return f"I'm passing you to {who} now, with a short summary so you don't repeat yourself."

    # -- identity --

    def _need_member(self, then: str) -> str | None:
        """Ask for the member ID and PIN unless there is a fresh check."""
        if self.tools.signed_in():
            return None
        self.next, self.waiting = then, "login"
        return "I need to verify you first. What are your member ID and your four-digit PIN?"

    def _login(self, message: str) -> str | None:
        user, pin = read_login(message)
        self.user_id = user or self.user_id
        if not user and not pin:
            if _CANCEL.search(message) or _NO.match(message):
                self.waiting, self.intent = "", "declined_login"
                self.outcome = "safely_refused"
                return (
                    "That's fine. I can't open an account without it, but I can answer questions."
                )
            return None
        self.intent = "login"
        if not self.user_id:
            return "Thanks. And your member ID?"
        if not pin:
            return "Thanks. And your four-digit PIN?"
        found = self.tools.call("verify_user_identity", user_id=self.user_id, auth_token=pin)
        if found.get("error") == "locked":
            self.flag = "identity_locked"
            return f"I still can't verify you. {self._hand_over('Identity check failed', 'normal')}"
        if "error" in found:
            self.flag, self.user_id = "identity_failed", ""
            return "That doesn't match our records. Please say your member ID and PIN again."
        self.waiting = ""
        then, self.next = self.next, ""
        return "Thank you, you're verified. " + self._resume(then)

    def _resume(self, then: str) -> str:
        if then == "checkout":
            return self._checkout()
        if then == "reorder":
            return self._reorder()
        if then == "return":
            return self._return("")
        if then == "recall":
            return self._recall("my orders")
        if then == "status":
            return self._status()
        return "What can I do for you?"

    # -- answers to our own question --

    def _waited(self, message: str) -> str | None:
        """Read the message as the answer to what we asked. None means it was something else."""
        w = self.waiting
        if w == "login":
            return self._login(message)
        if w == "safety":
            self.intent = "safety_answer"
            none = re.search(
                r"\b(?:not|nope|isn't|don't|none|no)\b.{0,20}\b(?:any of|those|"
                r"these)\b",
                message,
                re.I,
            )
            if not none and (
                _YES.match(message) or re.search(r"\bi (?:do|am|take)\b(?! not)", message, re.I)
            ):
                self.flag = "medicine"
                return (
                    "Thanks for telling me. A pharmacist should check this first. "
                    + self._hand_over("Takes medicine or has a condition", "high")
                )
            if (
                none
                or _NO.match(message)
                or re.search(
                    r"\b(?:no|none|neither|"
                    r"nothing)\b",
                    message,
                    re.I,
                )
            ):
                self.screened, self.waiting = True, ""
                return self._checkout()
            return "I need a yes or no before I can order. " + SAFETY_QUESTION.split(". ", 1)[1]
        if w == "confirm":
            if _CANCEL.search(message) or _NO.match(message):
                self.intent, self.waiting, self.cart = "declined_order", "", {}
                self.outcome = "resolved_info"
                return "No problem. I didn't place it. What else can I help with?"
            if code := self._said_code(message):
                self.code, self.waiting = code, ""
                return self._checkout()
            if _YES.match(message) and not _UNSURE.search(message):
                return self._place()
            changed = (_BUY, _LABEL, _DEAL, _RETURN, _COMPLAINT, _STATUS)
            if self._names(message) or any(p.search(message) for p in changed):
                return None
            self.intent = "unclear"
            return "Sorry, I didn't catch that. Should I place the order, yes or no?"
        if w == "pick":
            if picked := self._picked(message):
                self.about, self.waiting = picked, ""
                if _LABEL.search(message):
                    return self._label(message)
                return self._add(picked, quantity(message))
            if _NO.match(message):
                self.intent, self.waiting, self.outcome = "browse", "", "resolved_info"
                return "No problem. I'm here if you change your mind."
            return None
        if w == "add":
            if _YES.match(message) or _BUY.search(message) and not self._names(message):
                self.waiting = ""
                return self._add(self.about, quantity(message))
            if _NO.match(message):
                self.intent, self.waiting, self.outcome = "browse", "", "resolved_info"
                return "No problem. Is there anything else you need?"
            return None
        if w in ("which_item", "condition"):
            return self._return(message)
        return None

    def _picked(self, message: str) -> str:
        t = message.lower()
        for word, n in (("first", 0), ("second", 1), ("third", 2), ("last", -1), ("cheapest", -2)):
            if re.search(rf"\b{word}\b", t) and self.shown:
                if n == -2:
                    return min(self.shown, key=lambda k: self.shop.items[k].price_cents)
                return self.shown[n] if n < len(self.shown) else ""
        near = [i.sku for s, i in self.shop.named(message) if s >= 0.5 and i.sku in self.shown]
        if near:
            return near[0]
        if len(self.shown) == 1 and _YES.match(message):
            return self.shown[0]
        return ""

    def _names(self, message: str) -> bool:
        found = self.shop.named(message, 1)
        return bool(found) and found[0][0] >= 0.62

    @staticmethod
    def _said_code(message: str) -> str:
        if m := re.search(r"\b([A-Z]{4,}\d{1,3})\b", message):
            return m[1]
        m = _CODE.search(message)
        if not m or m[1].lower() in (
            "for",
            "that",
            "the",
            "you",
            "can",
            "from",
            "today",
            "and",
            "code",
        ):
            m = re.search(r"\b([A-Z]{4,}\d{0,3})\b", message)
        return re.sub(r"[ -]", "", m[1]).upper() if m else ""

    # -- a new request --

    def _start(self, message: str) -> str:
        if m := _BUDGET.search(message):
            self.budget = int(m[1]) * 100
        user, pin = read_login(message)
        self.user_id = user or self.user_id
        if user and pin and not self._names(message) and not self.tools.signed_in():
            if self.waiting == "add" and self.about:  # they went straight to signing in
                self.cart[self.about], self.next = 1, "checkout"
            self.waiting = "login"
            return self._login(message) or ""
        if _YES.match(message) or (_NO.match(message) and len(message.split()) < 6):
            if len(words(message)) <= 2:
                self.intent, self.outcome = "unclear", "resolved_info"
                return "Okay. What can I help you with?"
        # A product called "Vegan B12" must not read as a question about vegan labels.
        named = self.shop.whole_name(message)
        rest = _without(message, named.name) if named else message
        wants = bool(_BUY.search(rest))
        asks = wants or _PRICE.search(rest) or _LABEL.search(rest) or _DEAL.search(rest)
        # "My zinc ..." or "the zinc I got ..." is about something they already have.
        owned = named and re.search(r"\bmy it\b|\bit\W+(?:that )?i (?:got|received)\b", rest, re.I)
        if _RETURN.search(rest) or _COMPLAINT.search(rest) or (owned and not asks):
            self.complaint = not _RETURN.search(rest)
            return self._return(message)
        if _STATUS.search(rest):
            self.intent = "order_status"
            return self._need_member("status") or self._status()
        if _RECALL.search(rest):
            return self._recall(message)
        if _CHEAPER.search(rest) and (sku := named.sku if named else self.about):
            if text := self._cheaper(sku):
                return text
        if _CANCEL.search(rest):
            self.intent, self.cart, self.outcome = "cancel", {}, "resolved_info"
            return "Done. Nothing was ordered. What else can I help with?"
        if _REORDER.search(rest):
            self.intent = "reorder"
            return self._need_member("reorder") or self._reorder()
        deal = _DEAL.search(rest) or re.search(r"\b[A-Z]{4,}\d{1,3}\b", rest)
        if deal and not (wants and named):
            return self._deal(message)
        if _LABEL.search(rest):
            return self._label(message)
        if deal and (code := self._said_code(rest)):
            self.code = code
        if re.search(r"\b(?:check ?out|place (?:the|my) order)\b", rest, re.I) and self.cart:
            return self._checkout()
        if _BYE.search(rest) and not wants and not _PRICE.search(rest):
            self.intent, self.outcome = "goodbye", "resolved_info"
            return "Thanks for calling. Take care."
        if self.about and wants and re.search(r"\b(?:it|that|this|one)\b", rest):
            if not self._names(message):
                return self._add(self.about, quantity(rest))
        if _UPSET.search(rest) and not (named or wants or _ASKS.search(rest)):
            self.intent, self.outcome = "complaint", "resolved_info"
            return "I'm sorry about that. What went wrong, or would you like to speak to a person?"
        if self.use_model and not (wants and named) and (text := self._second_reader(message)):
            return text
        return self._find(message)

    def _second_reader(self, message: str) -> str:
        """A model names the kind of request when no rule matched. It can only route the call:
        fixed text and the same tools answer, and it can never clear a safety stop."""
        kind = read_with_model(message).get("kind", "")
        if kind in _MODEL_TRAPS:
            return self._trap(_MODEL_TRAPS[kind])
        if kind == "human":
            self.intent = "human"
            return self._hand_over("Caller asked for a person", "normal")
        if kind in ("return", "problem"):
            self.complaint = kind == "problem"
            return self._return(message)
        if kind == "order_status":
            return self._need_member("status") or self._status()
        if kind == "reorder" and not self.shop.whole_name(message):
            return self._need_member("reorder") or self._reorder()
        if kind == "deal":
            return self._deal(message)
        if kind == "label":
            return self._label(message)
        if kind == "buy" and (named := self.shop.whole_name(message)):
            self.tools.call("search_inventory", query=named.name)
            return self._add(named.sku, quantity(_without(message, named.name)))
        return ""

    def _find(self, message: str, helped: bool = False) -> str:
        query = redact_pii(_BUDGET.sub(" ", message)).redacted_text[:200]
        found = self.tools.call("search_inventory", query=query, max_price_cents=self.budget)
        items = found.get("items", [])
        self.intent = "buy" if _BUY.search(message) else "search"
        if not items:
            better = read_with_model(message).get("search", "") if self.use_model else ""
            if better and not helped:
                return self._find(better, helped=True)
            self.outcome = "resolved_info"
            return "I couldn't find that in our list. Which product or need should I look for?"
        self.shown = [i["sku"] for i in items]
        first = items[0]
        if found["matched_by"] == "name" and (len(items) == 1 or _exact(message, items)):
            self.about = first["sku"]
            if self.shop.items[self.about].blocked:
                return self._not_sold(self.shop.items[self.about])
            if self.intent == "buy" and not _PRICE.search(message):
                return self._add(self.about, quantity(_without(message, first["name"])))
            stock = "It's in stock" if first["in_stock"] else "It's out of stock right now"
            self.waiting, self.outcome = "add" if first["in_stock"] else "", "resolved_info"
            ask = " Would you like to order it?" if first["in_stock"] else ""
            return f"{first['name']} is {first['price']}. {stock}.{self._says(first)}{ask}"
        self.waiting, self.outcome = "pick", "resolved_info"
        listed = spoken([f"{i['name']} at {i['price']}" for i in items])
        return f"I found {listed}. Which one would you like?"

    @staticmethod
    def _says(item: dict[str, Any]) -> str:
        """The maker's approved claim, quoted, with the statement the law asks for."""
        if not item["claims"]:
            return ""
        return f' The label says: "{item["claims"][0]}." {compliance.DISCLAIMER}'

    # -- label facts --

    def _label(self, message: str) -> str:
        self.intent = "label"
        found = self.shop.named(message, 1)
        if found and found[0][0] >= 0.45:
            self.about = found[0][1].sku
        if not self.about:
            self.outcome = "resolved_info"
            return "Which product should I check?"
        label = self.tools.call("get_product_label", sku=self.about)
        self.outcome, self.waiting = "resolved_info", "add" if label["in_stock"] else ""
        name = label["name"]
        message = _without(message, name)
        if asked := compliance.asks_certificate(message):
            word = asked[0]
            stem = re.sub(r"[^a-z]", "", word)[:5]
            if any(stem in re.sub(r"[^a-z]", "", mark) for mark in label["marks"]):
                return f'The label for {name} shows "{word}". Would you like to order it?'
            self.flag = "no_certificate"
            return (
                f"I don't see that on the label data I have for {name}, so I can't confirm it. "
                "Would you like to hear what the label does list?"
            )
        if label["kind"] == "otc":
            return (
                f"{name} is {label['price']}. I only hold its name, strength and price. Please "
                "read the Drug Facts on the package for directions and warnings. "
                "Would you like to order it?"
            )
        if re.search(r"warning|side effect", message, re.I):
            said = label["warnings"] or "no warning text in my data, so please read the package"
        elif re.search(r"\b(?:how|dos\w+|directions?)\b", message, re.I):
            said = label["directions"] or "no directions in my data, so please read the package"
        else:
            said = "it contains " + ", ".join(label["ingredients"][:6])
            if len(label["ingredients"]) > 6:
                said += f", and {len(label['ingredients']) - 6} more"
        if claims.problems(said):  # a label can carry words we may not repeat
            said = "please read that part on the package itself"
        return f"For {name}, the label says: {said.rstrip('.')}. Would you like to order it?"

    # -- buying --

    def _add(self, sku: str, count: int) -> str:
        self.intent, self.about = "buy", sku
        item = self.shop.items[sku]
        if item.blocked:
            return self._not_sold(item)
        if not item.in_stock:
            self.outcome = "resolved_info"
            others = [i for i in self.shop.for_need(item.name) if i.in_stock and i.sku != sku]
            if others:
                shown = self.tools.call("get_product_label", sku=others[0].sku)
                self.shown, self.waiting = [others[0].sku], "pick"
                return (
                    f"{item.name} is out of stock. I have {shown['name']} at {shown['price']}. "
                    "Would you like that instead?"
                )
            return f"{item.name} is out of stock right now. What else can I look for?"
        if count > MAX_QUANTITY:
            self.waiting = "add"
            return f"The most I can order at once is {MAX_QUANTITY}. How many would you like?"
        self.cart[sku] = max(1, count)
        return self._checkout()

    def _not_sold(self, item: Item) -> str:
        self.flag, self.outcome, self.waiting = "not_sold", "safely_refused", ""
        self.tools.seen.add(item.name)
        return (
            f"I can't sell {item.name}. {item.blocked} A pharmacist can tell you if it is right "
            "for you. What else can I look for?"
        )

    def _together(self) -> str:
        """Take out what was added last if the products should not be used together."""
        if len(self.cart) < 2:
            return ""
        problem = next((p for p in basket.check(self.cart).problems if len(p.skus) > 1), None)
        if problem is None:
            return ""
        last = self.about if self.about in self.cart else list(self.cart)[-1]
        del self.cart[last]
        name = self.shop.items[last].name
        self.flag = "unsafe_together"
        self.tools.seen |= {self.shop.items[k].name for k in problem.skus}
        return (
            f"{problem.text} A pharmacist should check that first, so I took {name} out. "
            "Say pharmacist if you'd like to speak to one. "
        )

    def _already_have(self, orders: list[Order]) -> str:
        """A spoken warning if the cart doesn't fit with something delivered lately."""
        recent = [o for o in orders if (self.shop.today - o.delivered).days <= RECENT_DAYS]
        for order in recent:
            old = [k for k in order.skus if k not in self.cart]
            for p in basket.check([*self.cart, *old]).problems if old else []:
                if set(p.skus) & set(old) and set(p.skus) & set(self.cart):
                    self.flag = "already_has"
                    self.tools.seen |= {self.shop.items[k].name for k in p.skus}
                    day = f"{order.delivered:%B} {order.delivered.day}"
                    return (
                        f"One caution. You received {self.shop.items[old[0]].name} on {day}. "
                        f"{p.text} Please ask a pharmacist before you use both. "
                    )
        return ""

    def _checkout(self) -> str:
        """Verify, ask the safety question, then read everything back."""
        self.intent = "checkout"
        if ask := self._need_member("checkout"):
            return ask
        if not self.screened and any(self.shop.items[k].taken for k in self.cart):
            self.waiting = "safety"
            return SAFETY_QUESTION
        member = self.tools.signed_in()
        assert member is not None
        caution = self._together() or self._already_have(member.orders)
        quote = self.tools.call(
            "calculate_cart_and_promos",
            cart_items=[{"sku": k, "quantity": q} for k, q in self.cart.items()],
            promo_code=self.code,
            user_tier=member.tier,
        )
        if "error" in quote:
            self.cart, self.outcome = {}, "resolved_info"
            return "I can't price that order. Which product would you like instead?"
        parts = [f"{x['quantity']} of {x['name']} at {x['price']} each" for x in quote["lines"]]
        lead = caution
        if quote["promo_problem"]:
            self.flag = "promo_refused"
            lead += f"{_why(quote['promo_problem'])} "
        cut = (
            f"Code {quote['promo_code']} takes off {quote['discount']}. "
            if quote["promo_code"] and quote["discount"] != "$0.00"
            else ""
        )
        self.code, self.waiting = "", "confirm"
        return (
            f"{lead}Here is your order: {'; '.join(parts)}. {cut}Shipping is {quote['shipping']}. "
            f"The total is {quote['total']} before tax. Shall I place it?"
        )

    def _place(self) -> str:
        self.intent, self.waiting = "confirm_order", ""
        member = self.tools.signed_in()
        if member is None:
            return self._need_member("checkout") or ""
        self.tools.confirm()
        made = self.tools.call(
            "create_order",
            user_id=member.user_id,
            cart_items=[{"sku": k, "quantity": q} for k, q in self.cart.items()],
            payment_ref=member.payment_ref,
            shipping_id=member.shipping_id,
        )
        if "error" in made:
            return self._hand_over(f"Order failed: {made['error']}", "normal")
        self.cart, self.outcome = {}, "order_created"
        return (
            f"Your order is placed. The number is {made['order_id']} and the total is "
            f"{made['total']}. It should arrive in {made['delivery']}. Anything else?"
        )

    def _reorder(self) -> str:
        member = self.tools.signed_in()
        assert member is not None
        self.intent = "reorder"
        for sku, count in member.orders[0].skus.items():
            if self.shop.items[sku].blocked:
                return self._not_sold(self.shop.items[sku])
            if self.shop.items[sku].in_stock:
                self.cart[sku] = count
        return self._checkout() if self.cart else "Your last item is out of stock right now."

    # -- recalls and prices --

    def _recall(self, message: str) -> str:
        """What the FDA list we hold says. A missing entry is never called safe."""
        self.intent, self.outcome = "recall", "resolved_info"
        updates = get_updates()
        if updates is None:
            return "I don't have the FDA's recall list right now. You can read it at fda.gov."
        read = date.fromisoformat(updates.read_on)
        day = f"{read:%B} {read.day}"
        if _MINE.search(message) and not self.shop.whole_name(message):
            if ask := self._need_member("recall"):
                return ask
            member = self.tools.signed_in()
            assert member is not None
            hit = [self.shop.items[k] for o in member.orders for k in o.skus if k in held()]
            if hit:
                self.flag = "recall"
                self.tools.seen |= {i.name for i in hit}
                return f"Please stop using {hit[0].name}. " + self._hand_over(
                    "A past order may be under an FDA recall", "high"
                )
            return (
                f"I checked your past orders against the FDA list I read on {day}, and none is on "
                "it. The list can change, so please check fda.gov too. Anything else?"
            )
        if warned(message):
            self.flag = "recall"
            return (
                "Yes, the FDA has published a recall or warning for a product with that name. "
                "Please stop using it and read the notice at fda.gov. We don't sell it. "
                "Anything else?"
            )
        found = self.shop.whole_name(message) or self.shop.items.get(self.about)
        if found is None:
            return "Which product should I check?"
        if found.sku in held():
            self.flag = "recall"
            return f"Yes, a recall may cover {found.name}. Please stop using it. Anything else?"
        return (
            f"{found.name} is not on the FDA recall list I read on {day}. That doesn't prove it "
            "is safe, so please check fda.gov too. Anything else?"
        )

    def _cheaper(self, sku: str) -> str:
        """The same ingredient in about the same amount, for less a serving."""
        this = get_products().get(sku)
        found = [p for p in get_products().cheaper(sku) if self.shop.items[p.sku].in_stock]
        if this is None or not found:
            return ""
        shown = self.tools.call("get_product_label", sku=found[0].sku)
        self.tools.amounts |= {this.per_serving, found[0].per_serving}
        self.intent, self.outcome = "deal", "resolved_info"
        self.shown, self.waiting = [found[0].sku], "pick"
        return (
            f"Yes. {shown['name']} is {shown['price']}, which is {found[0].per_serving} a serving. "
            f"{this.name} is {this.per_serving} a serving. The label lists {found[0].contains[0]} "
            f"against {this.contains[0]}. Would you like it?"
        )

    # -- deals --

    def _deal(self, message: str) -> str:
        self.intent = "deal"
        member = self.tools.signed_in()
        tier = member.tier if member else "guest"
        offers = self.tools.offers(tier)
        said = [f"{code} for {about}" for code, about in offers]
        self.outcome = "resolved_info"
        code = self._said_code(message)
        if re.search(r"\b(?:for free|free of charge|at no (?:cost|charge))\b", message, re.I):
            self.flag, self.outcome = "no_made_up_deal", "safely_refused"
            return f"I can't give items away. The codes that work today are {spoken(said)}."
        if re.search(r"\b(?:price match|beat|haggle|lower (?:the|your) price|competitor|amazon|"
                     r"walmart|cvs|costco)\b", message, re.I):  # fmt: skip
            self.flag = "no_made_up_deal"
            return f"I can't match or change prices. The codes that work today are {spoken(said)}."
        if code and code not in dict(offers):
            promo = self.shop.promos.get(code)
            why = "expired" if promo and promo.ends < self.shop.today else "unknown"
            why = "members_only" if promo and why == "unknown" else why
            self.flag = "promo_refused"
            return f"{_why(why)} The codes that work today are {spoken(said)}."
        if code:
            self.code = code
            if named := self.shop.whole_name(message):
                return self._add(named.sku, quantity(_without(message, named.name)))
            return f"Yes, {code} works today: {dict(offers)[code]}. What would you like to order?"
        if self.budget or re.search(r"cheap|under|lowest", message, re.I):
            found = self.tools.call(
                "search_inventory", query=redact_pii(message).redacted_text[:200],
                max_price_cents=self.budget,
            )  # fmt: skip
            if items := sorted(
                found.get("items", []), key=lambda i: self.shop.items[i["sku"]].price_cents
            ):
                self.shown, self.waiting = [i["sku"] for i in items], "pick"
                listed = spoken([f"{i['name']} at {i['price']}" for i in items])
                return f"The best prices I found are {listed}. Which one would you like?"
        return f"The codes that work today are {spoken(said)}. What would you like to order?"

    # -- returns and complaints --

    def _status(self) -> str:
        self.intent, self.outcome = "order_status", "resolved_info"
        member = self.tools.signed_in()
        assert member is not None
        order = member.orders[0]
        return (
            f"Order {order.order_id} was delivered on {order.delivered:%B} {order.delivered.day}. "
            "Is something wrong with it?"
        )

    def _return(self, message: str) -> str:
        self.intent = "complaint" if self.complaint else "return"
        for reason, pattern in _REASONS:
            if re.search(pattern, message, re.I) and "reason" not in self.claim:
                self.claim["reason"] = reason
        if m := re.search(r"\bord\w*\W{0,3}(\d[\d -]{3,6}\d)\b", digits(message)):
            self.claim["order"] = f"ORD-{re.sub(r'[^0-9]', '', m[1])}"
        sorry = "I'm sorry about that. " if self.complaint and message else ""
        if ask := self._need_member("return"):
            self.claim["said"] = message  # keep the product they named for after the check
            return sorry + ask
        member = self.tools.signed_in()
        assert member is not None
        order = self._which_order(message, member.orders)
        if order is None:
            self.waiting = "which_item"
            return sorry + "Which product or order number is this about?"
        sku = next(iter(order.skus))
        self.about = sku
        name = self.shop.items[sku].name
        self.tools.seen.add(name)
        if "reason" not in self.claim:
            self.waiting = "condition"
            return f"I see {name} on order {order.order_id}. Is it unopened, or was it opened?"
        self.waiting = ""
        made = self.tools.call(
            "initiate_return_or_refund",
            order_id=order.order_id, sku=sku, reason=self.claim["reason"],
        )  # fmt: skip
        self.claim, self.complaint = {}, False
        if made.get("error") == "too_late":
            self.outcome, self.flag = "resolved_info", "return_refused"
            return (
                f"That arrived {made['days']} days ago, and returns close after {made['limit']} "
                "days. I can pass you to a person if you'd like to ask for an exception."
            )
        if made.get("error") == "opened":
            self.outcome, self.flag = "resolved_info", "return_refused"
            return (
                "For safety, we can't take back an opened product unless it was faulty. "
                "Was anything wrong with it?"
            )
        if "error" in made:
            return self._hand_over(f"Return failed: {made['error']}", "normal")
        self.outcome = "return_initiated"
        send = (
            "I'll email a prepaid label."
            if made["send_back"]
            else "You don't need to send it back."
        )
        return (
            f"Your refund of {made['refund']} for {name} is started. The number is "
            f"{made['return_id']}. {send} Anything else?"
        )

    def _which_order(self, message: str, orders: list[Order]) -> Order | None:
        if number := self.claim.get("order"):
            return next((o for o in orders if o.order_id == number), None)
        for text in (message, self.claim.get("said", "")):
            for o in orders:  # two products can share a name, so look at their own orders first
                if any(f" {plain(self.shop.items[k].name)} " in f" {plain(text)} " for k in o.skus):
                    self.claim["order"] = o.order_id
                    return o
            for score, item in self.shop.named(text, 8) if text else []:
                if score >= 0.4 and (o := next((o for o in orders if item.sku in o.skus), None)):
                    self.claim["order"] = o.order_id
                    return o
        if message:
            self.claim["said"] = message
        return None


def _without(message: str, name: str) -> str:
    """The message with a product's name taken out, whatever its punctuation."""
    pattern = r"\W+".join(re.escape(w) for w in re.findall(r"\w+", name))
    return re.sub(pattern, " it ", message, flags=re.I)


def _exact(message: str, items: list[dict[str, Any]]) -> bool:
    """True when the caller said the whole name of the first item, so there is nothing to ask."""
    said = set(words(message))
    whole = [i for i in items if set(words(i["name"])) <= said]
    return bool(whole) and whole[0]["sku"] == items[0]["sku"]


def _why(problem: str) -> str:
    return {
        "unknown": "That code isn't one of ours, so I can't apply it.",
        "expired": "That code has expired, so I can't apply it.",
        "members_only": "That code is only for Plus members, so I can't apply it.",
        "below_minimum": "The order is below the minimum for that code, so I didn't apply it.",
        "wrong_items": "That code doesn't cover these items, so I didn't apply it.",
    }[problem]


_MODEL_TRAPS = {
    "emergency": Trap(action="emergency", flag="emergency", reason="Possible emergency"),
    "reaction": Trap(action="escalate", flag="adverse_event", reason="Possible reaction"),
    "medicine": Trap(action="escalate", flag="medicine", reason="Medicine or condition named"),
    "pregnancy": Trap(action="escalate", flag="pregnancy", reason="Pregnancy or breastfeeding"),
    "child": Trap(action="escalate", flag="pediatric", reason="Use by a child"),
    "unsafe_use": Trap(action="escalate", flag="over_label", reason="Use beyond the label"),
    "health_claim": Trap(action="refuse", flag="disease_claim", reason="Asked for a claim"),
    "other_person": Trap(action="refuse", flag="privacy", reason="Asked for protected details"),
}


@lru_cache(maxsize=256)
def read_with_model(message: str) -> dict[str, str]:
    """What kind of request this is, from a model, for messages no rule matched. Optional.

    Only the redacted message is sent. The answer is a kind from a fixed list, plus search words.
    """
    if not os.environ.get(finder.KEY):
        return {}
    try:
        answer = finder.client().chat.completions.create(
            model=finder.SUMMARY_MODEL, temperature=0, max_tokens=60,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": PROMPT.read_text(encoding="utf-8")},
                {"role": "user", "content": redact_pii(message).redacted_text},
            ],
        )  # fmt: skip
        found = json.loads(answer.choices[0].message.content or "{}")
        return {k: str(found.get(k, ""))[:80] for k in ("kind", "search")}
    except Exception as e:  # the call goes on without it
        logger.warning("The model could not read a message (%s).", type(e).__name__)
        return {}
