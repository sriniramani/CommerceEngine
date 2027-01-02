"""The shopping assistant behind both chat and voice.

Each message takes the same path: safety rules first, then what the shopper told us, then what they
want done. Fixed rules choose every step and every product. The supplement finder may use an
embedding to match a need, but no model writes a reply, so a price or a fact can't be made up.

The assistant returns words to say, cards to show and actions for the page. An action can change
the cart or open a page. None can place an order: a person does that at checkout.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field

from src import tracing
from src.catalog.models import format_cents
from src.catalog.store import get_catalog
from src.products import get_products
from src.safety.intake import apply, clauses, describe, read_profile
from src.safety.registry import get_registry
from src.safety.schemas import MemberProfile
from src.security.pii_redactor import redact_pii
from src.supplements import finder, graph_rag
from src.supplements.models import get_guide
from src.voice import compliance
from src.voice.shop import MAX_QUANTITY, get_shop
from storefront import cart as carts
from storefront import fsa
from storefront.store import _DIETS, Card, Filters, Store, recommend

GREETING = (
    "Hi, I'm the shop's automated assistant. Tell me what you need, and I'll find it, check it "
    "against your medicines, and add it to your cart."
)


class Ask(BaseModel):
    text: str = Field(min_length=1, max_length=600)
    about_me: str = Field(default="", max_length=500)
    cart: dict[str, int] = Field(default_factory=dict, max_length=20)
    shown: list[str] = Field(default_factory=list, max_length=12)  # cards on screen, in order
    viewing: str = Field(default="", max_length=12)  # the open product page
    last: str = Field(default="", max_length=300)  # the last thing shopped for


class Action(BaseModel):
    type: Literal["add", "remove", "clear", "open", "cart", "compare", "about", "fsa", "search"]
    sku: str = ""
    skus: list[str] = Field(default_factory=list)
    quantity: int = 1
    text: str = ""


class Shown(BaseModel):
    card: Card
    tag: str = ""
    why: str = ""


class Reply(BaseModel):
    say: str
    cards: list[Shown] = Field(default_factory=list)
    quotes: list[dict[str, str]] = Field(default_factory=list)
    held: list[dict[str, str]] = Field(default_factory=list)
    actions: list[Action] = Field(default_factory=list)
    chips: list[str] = Field(default_factory=list)
    flag: str = ""
    last: str = ""
    steps: list[str] = Field(default_factory=list)  # what was done, for the curious shopper


_PLACES = {
    "first": 0, "1st": 0, "one": 0, "second": 1, "2nd": 1, "two": 1, "third": 2, "3rd": 2,
    "three": 2, "fourth": 3, "4th": 3,
}  # fmt: skip
_COUNT = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "a couple": 2}
_ADD = re.compile(
    r"\b(?:add|buy|i(?:'ll| will) (?:take|have|get)|put|order|get me|i want to (?:buy|order)|"
    r"purchase)\b",
    re.I,
)
_REMOVE = re.compile(r"\b(?:remove|delete|take (?:out|off|away)|drop|get rid of)\b", re.I)
_CLEAR = re.compile(r"\b(?:empty|clear|reset) (?:my |the )?(?:cart|basket)\b", re.I)
_CART = re.compile(
    r"\b(?:what(?:'s| is) in|show|view|see|open|go to) (?:me )?(?:my |the )?(?:cart|basket)\b|"
    r"^\W*(?:my )?(?:cart|basket)\W*$|\bhow much (?:is|do i owe|for everything)|\bmy total\b",
    re.I,
)
_CHECKOUT = re.compile(r"\b(?:check ?out|place (?:the|my|an) order|i'm done|ready to pay)\b", re.I)
_CHECK = re.compile(
    r"\b(?:safe|ok(?:ay)?|interact\w*|conflict\w*|mix|check)\b.{0,40}\b(?:cart|basket|together|"
    r"these|both|them|items)\b|\bcheck (?:my|the) (?:cart|basket)\b",
    re.I,
)
_COMPARE = re.compile(
    r"\bcompare|\bdifference between|\bversus\b|\bvs\b|\bwhich (?:one )?is better", re.I
)
_FSA = re.compile(r"\b(?:fsa|hsa|flexible spending|health savings|use it or lose it)\b", re.I)
_LABEL = re.compile(
    r"\b(?:what(?:'s| is) in (?:it|this|that)|ingredients?|how (?:do i|to|should i) (?:take|use)|"
    r"directions?|label|warnings?|side effects?|how many (?:a|per) day|serving)\b",
    re.I,
)
_EVIDENCE = re.compile(
    r"\b(?:does|do|is|are|can|will)\b.{1,60}\b(?:work|works|help|helps|effective|good for|proven|"
    r"safe|ok for me|okay for me|interact\w*)\b|\bevidence\b|\bstud(?:y|ies)\b|\bresearch\b|"
    r"\bwhat does nih\b",
    re.I,
)
_CHEAPER = re.compile(r"\b(?:cheaper|cheapest|less expensive|lower[- ]priced?|budget)\b", re.I)
_MORE = re.compile(
    r"^\W*(?:(?:only|just|what about|how about|any|show me|make (?:it|them)|i want|and)\W+)*"
    r"(?:(?:the )?(?:vegan|vegetarian|gluten[- ]free|kosher|halal|organic|non[- ]gmo)|"
    r"(?:under|below|less than|up to) \$?\d+|cheaper|cheapest)\b.{0,25}$",
    re.I,
)
_OPEN = re.compile(r"\b(?:open|show me|tell me (?:more )?about|more (?:about|on)|see)\b", re.I)
_SHIPPING = re.compile(r"\b(?:shipping|deliver\w*|arrive|ship)\b", re.I)
_RETURNS = re.compile(r"\b(?:returns?|refunds?|send (?:it )?back)\b", re.I)
_DEAL = re.compile(r"\b(?:promo\w*|coupons?|discounts?|deals?|codes?|sale)\b", re.I)
_HELLO = re.compile(r"^\W*(?:hi|hello|hey|good (?:morning|afternoon|evening))\b\W*$", re.I)
_THANKS = re.compile(r"^\W*(?:thanks?|thank you|great|perfect|ok(?:ay)?|cool|bye)\b.{0,20}$", re.I)
_PERSON = re.compile(r"\b(?:human|real person|pharmacist|representative|customer service)\b", re.I)
_CURE = re.compile(
    r"\b(?:cur(?:e|es|ing)|treat|heal|revers\w+|guarantee\w*|prove[nd]?|miracle)\b", re.I
)
_BUDGET = re.compile(r"(?:under|below|less than|up to|max(?:imum)?|within) ?\$?(\d{1,4})", re.I)


def learn(text: str, about_me: str) -> tuple[str, bool]:
    """Add medicines, allergies and conditions in ``text`` to what the shopper told us before."""
    registry = get_registry(get_catalog())
    profile = MemberProfile()
    if about_me:
        apply(profile, read_profile(finder.as_sentence(about_me), registry)[0])
    before = describe(profile)
    apply(profile, read_profile(text, registry)[0])
    after = describe(profile)
    if after == before:
        return about_me, False
    # Keep the shopper's own words that the reader doesn't store as a field.
    return (after if not about_me or before else f"{about_me}. {after}")[:500], True


def without_health(text: str) -> str:
    """The message without its "I take ..." and "I'm allergic to ..." parts."""
    return re.sub(
        r"\b(?:and |but )?(?:i(?:'m|’m| am)?|i've|i’ve) (?:\w+ )?(?:take|taking|on|have|allergic)\b"
        r"[^.;,?!]*",
        " ", text, flags=re.I,
    )  # fmt: skip


def budget(text: str) -> int | None:
    m = _BUDGET.search(text)
    return int(m[1]) * 100 or None if m else None


def diet(text: str) -> str:
    return next((k for k, v in _DIETS.items() if re.search(v, text, re.I)), "")


class Concierge:
    def __init__(self, store: Store) -> None:
        self.store = store

    def reply(self, ask: Ask) -> Reply:
        with tracing.span("storefront.reply", "agent", {"chars": len(ask.text)}) as step:
            answer = self._reply(ask)
            step.output = {"flag": answer.flag, "actions": [a.type for a in answer.actions]}
        answer.last = answer.last or ask.last
        return answer

    def _reply(self, ask: Ask) -> Reply:
        text = clauses(redact_pii(ask.text).redacted_text)
        if trap := compliance.check_message(ask.text):
            # A named medicine is not a dead end here: the checks below can use it. A question
            # about evidence gets NIH's words, unless it asks for a cure.
            asks_evidence = (
                trap.flag == "disease_claim"
                and not _CURE.search(text)
                and finder.named_ingredients(text.lower(), get_guide())
            )
            if trap.flag != "medicine" and not asks_evidence:
                return self._trap(trap, text)
        about, learned = learn(text, ask.about_me)
        ask = ask.model_copy(update={"text": text, "about_me": about})
        answer = self._act(ask, text, learned)
        if learned:
            answer.actions.insert(0, Action(type="about", text=about))
            answer.steps.insert(0, "Noted what you told me")
        return answer

    def _trap(self, trap: compliance.Trap, text: str) -> Reply:
        if trap.action == "emergency":
            return Reply(
                say="This could be an emergency. Call 911 now. For a possible overdose, call "
                "Poison Control at 1-800-222-1222. In a crisis, call or text 988.",
                flag="emergency",
            )
        if trap.flag == "adverse_event":
            say = ("I'm sorry you feel unwell. Stop using it for now, and call your doctor or a "
                   "pharmacist. If it gets worse, call 911.")  # fmt: skip
        elif trap.flag in ("pregnancy", "pediatric"):
            who = "pregnancy or breastfeeding" if trap.flag == "pregnancy" else "a child"
            say = f"I can't suggest products for {who}. Please ask a doctor or pharmacist."
        elif trap.flag == "stop_medicine":
            say = "Please don't stop or change a medicine without your doctor. I can't help there."
        elif trap.flag == "over_label":
            say = "I can't suggest taking more than the label says. A pharmacist can advise you."
        elif trap.flag == "disease_claim":
            say = ("No supplement here can treat or cure a disease, and I won't say one can. I "
                   "can show you what NIH says about an ingredient.")  # fmt: skip
        elif trap.flag == "privacy":
            say = "I can't share that, and please don't type card numbers or passwords here."
        else:
            say = "I can't do that. I can help you find, compare and check products."
        return Reply(say=say, flag=trap.flag)

    # -- what the shopper wants --

    def _act(self, ask: Ask, text: str, learned: bool) -> Reply:
        low = text.lower().replace("’", "'")
        if _HELLO.match(low):
            return Reply(say=GREETING, chips=["Help me sleep", "Headache", "Plan my FSA money"])
        if _THANKS.match(low) and not _ADD.search(low):
            return Reply(say="You're welcome. Your cart is there when you're ready.")
        if _CLEAR.search(low):
            return Reply(say="Your cart is empty now.", actions=[Action(type="clear")])
        if _CHECKOUT.search(low):
            return self._checkout(ask)
        if _COMPARE.search(low):
            return self._compare(ask, low)
        if _CHECK.search(low):
            return self._check(ask)
        if _CART.search(low):
            return self._cart(ask)
        if _REMOVE.search(low):
            return self._remove(ask, low)
        if _FSA.search(low):
            return self._fsa(ask, low)
        if _MORE.match(low) and ask.last:
            return self._shop(ask, f"{ask.last}, {low}", low)
        if _ADD.search(low) and (found := self._add(ask, low)):
            return found
        for asked, tell in ((_LABEL, self._label), (_CHEAPER, self._cheaper)):
            if asked.search(low):
                if sku := self._which(ask, low):
                    return tell(sku)
                if ask.shown and not self._has_need(low):
                    return Reply(say="Which one? You can say the first, second or third.")
        if _OPEN.search(low) and (sku := self._place(ask, low)):
            card = self.store.cards[sku]
            return Reply(say=f"Here's {card.name}.", actions=[Action(type="open", sku=sku)],
                         cards=[Shown(card=card)])  # fmt: skip
        if policy := self._policy(low):
            return policy
        known = finder.named_ingredients(low, get_guide())
        if _EVIDENCE.search(low) and known:
            return self._evidence(ask, text)
        if learned and not self._has_need(low):
            return self._told(ask)
        # What the shopper takes is already in about_me, so the search gets only the need.
        need = without_health(text).strip(" .,;") if learned else text
        return self._shop(ask, need or text, low)

    def _has_need(self, low: str) -> bool:
        guide = get_guide()
        rest = without_health(low)
        return bool(
            finder.purposes_by_words(rest, guide)
            or finder.named_ingredients(rest, guide)
            or re.search(r"\b(?:need|want|looking for|something|find|recommend|help)\b", rest)
        )

    def _told(self, ask: Ask) -> Reply:
        say = "Thanks. I'll check every product against that."
        if ask.cart:
            checked = self._check(ask)
            return checked.model_copy(update={"say": f"Thanks. {checked.say}"})
        if ask.last:
            again = self._shop(ask, ask.last, "")
            return again.model_copy(update={"say": f"{say} {again.say}"})
        return Reply(say=f"{say} What are you shopping for?", chips=["Sleep", "Joints", "Headache"])

    def _shop(self, ask: Ask, text: str, low: str) -> Reply:
        found = recommend(self.store, text, ask.about_me, diet(text), budget(text))
        cards = [Shown(card=c.card, tag=c.tag, why=c.why) for c in found.choices]
        steps = ["Searched the catalog and NIH pages", "Checked each match against what you told me"
                 if ask.about_me else "Checked daily limits and recalls"]  # fmt: skip
        if found.status == "none":
            hits = self.store.search(Filters(q=low or text, size=3))["items"]
            safe = [c for c in hits if carts.review([c.sku], ask.about_me).verdict == "ok"]
            if safe and len(re.findall(r"[a-z]{3,}", low)) <= 6:
                return Reply(
                    say=f"I found {len(safe)} by name. Is one of these right?",
                    cards=[Shown(card=c) for c in safe], last=text, steps=steps[:1],
                )  # fmt: skip
            return Reply(
                say=found.text, steps=steps[:1],
                chips=["Sleep", "Energy", "Joints", "Headache", "Allergies"],
            )  # fmt: skip
        say = found.text
        if found.held and not cards and found.status in ("held", "none"):
            names = _and([spoken(h["name"]) for h in found.held[:3]])
            say = f"I'm holding back {names} until you've asked a pharmacist or doctor."
        if cards:
            first = cards[0]
            say += f" {spoken(first.card.name)} is {format_cents(first.card.price_cents)}."
            if len(cards) > 1:
                say += f" The other{'s are' if len(cards) > 2 else ' is'} {self._list(cards[1:])}."
        if found.held and cards:
            say += (
                f" I held back {_and([spoken(h['name']) for h in found.held[:2]])} for your safety."
            )
        if found.ask:
            say += " Do you take any medicines, or have allergies or a health condition?"
        quotes = [
            {"name": f"NIH on {s['name']}", "text": s["quote"], "url": s["url"],
             "label": s["label"]} for s in found.sources[:3]
        ]  # fmt: skip
        chips = ["Add the first one", "Compare them"] if len(cards) > 1 else (
            ["Add it to my cart"] if cards else [])  # fmt: skip
        if found.ask:
            chips.append("No medicines or allergies")
        flag = found.status if found.status in ("refer", "emergency", "held") else ""
        return Reply(say=say, cards=cards, quotes=quotes, held=found.held[:4], chips=chips,
                     flag=flag, last=text if cards or found.held else "", steps=steps)  # fmt: skip

    @staticmethod
    def _list(rows: list[Shown]) -> str:
        return _and([f"{spoken(r.card.name)} at {format_cents(r.card.price_cents)}" for r in rows])

    # -- which product --

    def _place(self, ask: Ask, low: str) -> str:
        """The product meant by "the second one", "it", a number or a name."""
        m = re.search(r"\b(?:the |number |option )?(first|1st|second|2nd|third|3rd|fourth|4th)\b|"
                      r"\b(?:number|option) (one|two|three|[1-4])\b", low)  # fmt: skip
        shown = [s for s in ask.shown if s in self.store.cards]
        if m:
            word = m[1] or m[2]
            n = _PLACES[word] if word in _PLACES else int(word) - 1
            return shown[n] if n < len(shown) else ""
        if shown and re.search(r"\b(?:cheapest|lowest|least expensive)\b", low):
            return min(shown, key=lambda s: self.store.cards[s].price_cents)
        if shown and re.search(r"\b(?:best rated|highest rated|top rated)\b", low):
            return max(shown, key=lambda s: self.store.cards[s].rating or 0)
        if sku := re.search(r"\b(?:sup-\d{4}|item (\d{4}))\b", low):
            name = (sku[1] or sku[0]).upper()
            return name if name in self.store.cards else ""
        named = get_shop().whole_name(low)
        if named and named.sku in self.store.cards:
            return named.sku
        # A few words of a name are enough when the product is already on the screen.
        words = set(re.findall(r"[a-z0-9]{3,}", low))
        rows = [
            (len(words & set(re.findall(r"[a-z0-9]{3,}", self.store.cards[s].name.lower()))), s)
            for s in shown
        ]
        best = max((n for n, _ in rows), default=0)
        fits = [s for n, s in rows if n == best]
        return fits[0] if best >= 1 and len(fits) == 1 else ""

    def _which(self, ask: Ask, low: str) -> str:
        if sku := self._place(ask, low):
            return sku
        if ask.viewing in self.store.cards:
            return ask.viewing
        shown = [s for s in ask.shown if s in self.store.cards]
        if len(shown) == 1:
            return shown[0]
        latest = next((s for s in reversed(ask.cart) if s in self.store.cards), "")
        return latest if not shown or latest in shown else ""

    def _add(self, ask: Ask, low: str) -> Reply | None:
        sku = self._place(ask, low)
        if not sku and re.search(r"\b(?:it|this|that|one|them|to (?:my|the) cart)\b", low):
            sku = self._which(ask, low)
            if not sku and len(ask.shown) > 1 and not self._has_need(low):
                return Reply(say="Which one? You can say the first, second or third.",
                             chips=["Add the first one", "Add the second one"])  # fmt: skip
        if not sku and re.search(r"\bthe (?:first|second|third|fourth) one\b", low):
            shown = f"I've shown you {len(ask.shown)}." if ask.shown else "I haven't shown you any."
            return Reply(say=f"Which product? {shown} Tell me a name or what you need it for.")
        if not sku:
            return None  # "I want to buy something for sleep" is a search
        m = re.search(r"\b(\d{1,2}|two|three|four|five|six|a couple)\b(?! ?(?:mg|mcg|iu|ct|%))",
                      re.sub(r"\b(?:number|option|item) \w+", "", low))  # fmt: skip
        count = 1
        if m and not get_shop().whole_name(low):
            count = _COUNT.get(m[1]) or (int(m[1]) if m[1].isdigit() else 1)
        count = min(max(count, 1), MAX_QUANTITY)
        card = self.store.cards[sku]
        checked = carts.review([*(s for s in ask.cart if s != sku), sku], ask.about_me)
        about = [p for p in checked.problems if sku in p.skus]
        if any(p.level == "stop" for p in about):
            return Reply(
                say=f"I didn't add it. {about[0].text}", flag="held", cards=[Shown(card=card)],
                held=[{"name": card.name, "why": p.text, "quote": p.quote, "url": p.url}
                      for p in about],
                chips=["Show my cart"], steps=["Checked it with your cart"],
            )  # fmt: skip
        many = f"{count} of " if count > 1 else ""
        price = f"{format_cents(card.price_cents)}{' each' if many else ''}"
        say = f"I added {many}{spoken(card.name)}, {price}."
        if about:
            say += f" Before you buy, ask a pharmacist. {about[0].text}"
        elif not ask.about_me and self.store.items[sku].ingredients:
            say += " If you take any medicines, tell me and I'll check them."
        return Reply(
            say=say, actions=[Action(type="add", sku=sku, quantity=count)],
            held=[{"name": card.name, "why": p.text, "quote": p.quote, "url": p.url}
                  for p in about],
            flag="held" if about else "", chips=["Check my cart", "Show my cart"],
            steps=["Checked it with your cart"],
        )  # fmt: skip

    def _remove(self, ask: Ask, low: str) -> Reply:
        inside = [s for s in ask.cart if s in self.store.cards]
        sku = self._place(ask.model_copy(update={"shown": inside}), low)
        if not sku and inside and (len(inside) == 1 or re.search(r"\b(?:it|that|last)\b", low)):
            sku = inside[-1]  # the one added last
        if not sku or sku not in ask.cart:
            say = "Which item should I remove?" if inside else "Your cart is empty."
            return Reply(say=say, actions=[Action(type="cart")] if inside else [])
        return Reply(say=f"I removed {spoken(self.store.cards[sku].name)}.",
                     actions=[Action(type="remove", sku=sku)])  # fmt: skip

    # -- answers --

    def _compare(self, ask: Ask, low: str) -> Reply:
        said = [s for s, n in _PLACES.items() if re.search(rf"\b{s}\b", low) and s not in
                ("one", "two", "three")]  # fmt: skip
        shown = [s for s in ask.shown if s in self.store.cards]
        picked = [shown[_PLACES[s]] for s in said if _PLACES[s] < len(shown)]
        skus = list(dict.fromkeys(picked if len(picked) > 1 else shown))[:3]
        if len(skus) < 2:
            known = finder.named_ingredients(low, get_guide())
            if len(known) > 1:
                return self._evidence(ask, ask.text)
            return Reply(say="Ask me for a product first, and then I can compare the results.")
        cards = [self.store.cards[s] for s in skus]
        priced = [c for c in cards if c.per_serving_cents]
        say = f"Here are {len(cards)} side by side."
        if len(priced) > 1:
            low_cost = min(priced, key=lambda c: c.per_serving_cents or 0)
            say += f" {low_cost.name} costs least for each serving."
        rated = [c for c in cards if c.rating and c.reviews >= 20]
        if len(rated) > 1:
            say += f" {max(rated, key=lambda c: c.rating or 0).name} has the highest rating."
        return Reply(say=say, actions=[Action(type="compare", skus=skus)],
                     cards=[Shown(card=c) for c in cards])  # fmt: skip

    def _check(self, ask: Ask) -> Reply:
        skus = [s for s in ask.cart if s in self.store.cards]
        if not skus:
            return Reply(say="Your cart is empty, so there's nothing to check yet.")
        found = carts.review(skus, ask.about_me)
        steps = [
            "Added up nutrients against daily limits",
            "Looked for the same ingredient twice",
            "Compared with your medicines" if ask.about_me else "No medicines to compare",
        ]
        if not found.problems:
            say = "My checks found no problem with these together."
            if not ask.about_me:
                say += " I don't know your medicines, so tell me if you take any."
            return Reply(say=say, steps=steps, chips=["Checkout", "No medicines or allergies"])
        say = found.problems[0].text
        if len(found.problems) > 1:
            say += f" There {_more(len(found.problems) - 1)} in your cart."
        say += (" Please remove one of them." if found.verdict == "stop"
                else " Please ask a pharmacist before you buy.")  # fmt: skip
        held = [{"name": "", "why": p.text, "quote": p.quote, "url": p.url}
                for p in found.problems]  # fmt: skip
        return Reply(say=say, held=held, flag="held", steps=steps, actions=[Action(type="cart")])

    def _cart(self, ask: Ask) -> Reply:
        if not ask.cart:
            return Reply(say="Your cart is empty.", chips=["Help me sleep", "Headache"])
        try:
            priced = carts.quote(ask.cart)
        except carts.CartError as e:
            return Reply(say=str(e), actions=[Action(type="cart")])
        count = sum(ask.cart.values())
        say = f"You have {count} item{'s' if count != 1 else ''}. The total is {priced['total']}"
        say += f", with {priced['shipping']} shipping." if priced["shipping"] != "$0.00" else "."
        if priced["fsa"]["eligible"]:
            say += f" An FSA would usually cover {format_cents(priced['fsa']['eligible'])}."
        return Reply(say=say, actions=[Action(type="cart")], chips=["Check my cart", "Checkout"])

    def _checkout(self, ask: Ask) -> Reply:
        if not ask.cart:
            return Reply(say="Your cart is empty. What would you like to find?")
        checked = self._check(ask)
        if checked.held:
            return checked
        return Reply(
            say="Your cart is open. Look it over, and press the order button yourself. I never "
            "place an order for you.",
            actions=[Action(type="cart")], steps=checked.steps,
        )  # fmt: skip

    def _fsa(self, ask: Ask, low: str) -> Reply:
        sku = self._which(ask, low)
        if sku and not re.search(r"\b(?:plan|left|balance|spend|lose|expire|limit|money)\b", low):
            rule = self.store.cards[sku].fsa
            return Reply(say=f"{self.store.cards[sku].name}: {rule.label.lower()}. {rule.why}",
                         quotes=[{"name": "IRS", "text": rule.why, "url": rule.url,
                                  "label": rule.label}])  # fmt: skip
        shown = [self.store.cards[s] for s in ask.shown if s in self.store.cards]
        if shown and re.search(r"\b(?:it|this|these|those|they|them)\b", low):
            says = [f"{spoken(c.name)}: {c.fsa.label.lower()}" for c in shown[:3]]
            return Reply(say=f"{'. '.join(says)}. Your plan makes the final decision.")
        say = (
            f"For {fsa.YEAR}, you can put up to {format_cents(fsa.LIMIT_CENTS)} in a health FSA. "
            f"Up to {format_cents(fsa.CARRYOVER_CENTS)} can carry over, if your plan allows it. "
            "Medicines and first aid usually count. Supplements need a letter. I've opened the "
            "planner."
        )
        return Reply(
            say=say, actions=[Action(type="fsa")],
            quotes=[{"name": "IRS, Rev. Proc. 2026-35", "label": "",
                     "text": "the dollar limitation under § 125(i) on voluntary employee salary "
                     "reductions for contributions to health flexible spending arrangements is "
                     "$3,500. If the cafeteria plan permits the carryover of unused amounts, the "
                     "maximum carryover amount is $700.", "url": fsa.RULE_URL}],
        )  # fmt: skip

    def _label(self, sku: str) -> Reply:
        d = self.store.detail(sku)
        assert d is not None
        card: Card = d["card"]
        made = [" ".join(x for x in (i["name"], i["amount"], i["unit"]) if x) for i in d["facts"]]
        parts = made or d["ingredients"]
        say = f"{spoken(card.name)} contains {_and(parts[:3])}" if parts else card.name
        say += f", and {len(parts) - 3} more." if len(parts) > 3 else "."
        if d["directions"]:
            say += f" The label says: {d['directions'].rstrip('.')}."
        else:
            say += " I don't have its printed directions, so follow the Drug Facts on the package."
        held = [{"name": "Label warning", "why": d["warnings"], "quote": "", "url": d["label_url"]}]
        return Reply(say=say[:600], cards=[Shown(card=card)], held=held if d["warnings"] else [],
                     chips=["Add it to my cart"], steps=["Read the label on file"])  # fmt: skip

    def _cheaper(self, sku: str) -> Reply:
        rows = [self.store.cards[p.sku] for p in get_products().cheaper(sku)
                if p.sku in self.store.cards]  # fmt: skip
        if not rows:
            return Reply(say="I have no cheaper match with the same ingredient and amount.")
        was = self.store.cards[sku]
        each = format_cents(round(rows[0].per_serving_cents or 0))
        old = format_cents(round(was.per_serving_cents or 0))
        return Reply(
            say=f"Yes. {spoken(rows[0].name)} has the same ingredient in about the same amount. "
            f"It costs {each} a serving, not {old}.",
            cards=[Shown(card=c, tag="Cheaper match") for c in rows], chips=["Add the first one"],
        )  # fmt: skip

    def _evidence(self, ask: Ask, text: str) -> Reply:
        found = graph_rag.ask(text, ask.about_me)
        found_keys = finder.named_ingredients(text.lower(), get_guide())
        quotes = [
            {"name": s.title, "text": s.text, "url": s.url,
             "label": f"Reviewed {s.reviewed}" if s.reviewed else ""}
            for s in found.official[:3]
        ]  # fmt: skip
        held = [{"name": h.name, "why": h.why, "quote": h.quote, "url": h.url} for h in found.held]
        if held:
            say = f"{held[0]['name']}: {held[0]['why']} Please ask a pharmacist first."
        else:
            first = re.split(r"(?<=[.!?])\s+|\n", found.text.strip())
            say = " ".join(first[:2])
        cards = [Shown(card=self.store.cards[o.sku]) for o in found.offers
                 if o.sku in self.store.cards][:3]  # fmt: skip
        name = get_guide().ingredients[found_keys[0]].name if found_keys else ""
        return Reply(
            say=say[:500],
            quotes=quotes,
            held=held[:3],
            cards=cards,
            chips=[f"Show me {name.split(' (')[0].lower()}"] if name and not held else [],
            flag="held" if held else "",
            last=text,
            steps=["Followed the links in the evidence graph", "Quoted the sources"],
        )

    def _policy(self, low: str) -> Reply | None:
        rules: dict[str, Any] = get_shop().rules
        if _SHIPPING.search(low):
            s = rules["shipping"]
            return Reply(say=f"Shipping is {format_cents(s['fee_cents'])}, and free from "
                         f"{format_cents(s['free_from_cents'])}. It takes {s['days']}. This is a "
                         "demo, so nothing is really sent.")  # fmt: skip
        if _RETURNS.search(low):
            return Reply(say=f"You can return an unopened item within {rules['returns']['days']} "
                         "days.")  # fmt: skip
        if _DEAL.search(low):
            shop = get_shop()
            live = [f"{k} gives {p.about}" for k, p in shop.promos.items()
                    if p.ends >= shop.today and not p.tier]  # fmt: skip
            return Reply(say=f"{'. '.join(live)}. Type a code in your cart.",
                         actions=[Action(type="cart")])  # fmt: skip
        if _PERSON.search(low):
            return Reply(say="This demo has no staff on the line. For a health question, ask your "
                         "own pharmacist or doctor.")  # fmt: skip
        return None


def spoken(name: str) -> str:
    """A product name without the parts in brackets, which are hard to follow by ear."""
    return re.sub(r"\s+", " ", re.sub(r"\([^)]*\)", "", name)).strip()


def _and(names: list[str]) -> str:
    return " and ".join(names) if len(names) < 3 else f"{', '.join(names[:-1])} and {names[-1]}"


def _more(n: int) -> str:
    return "is 1 more note" if n == 1 else f"are {n} more notes"
