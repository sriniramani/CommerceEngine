"""Search, filters, product pages and guided picks over the one product list in ``src.products``.

Only products that may be offered to an adult are here: in stock, not recalled, not above a daily
limit, and not made for children.
"""

from __future__ import annotations

import re
from collections import Counter
from functools import cached_property, lru_cache
from typing import Any, Literal

from pydantic import BaseModel, Field

from src import basket
from src.catalog.models import format_cents
from src.catalog.store import get_catalog
from src.products import Listing, get_products
from src.supplements import finder
from src.supplements.models import get_guide, get_inventory
from storefront import cart, fsa

Sort = Literal["best", "price", "serving", "rating"]
GRADES = {
    "nutrient": "Your body needs it",
    "some": "Some evidence",
    "unclear": "Not clear yet",
    "not_shown": "Not shown to help",
}
_DIETS = {
    "Vegan": r"\bvegan",
    "Vegetarian": r"vegetarian|\bvegan",
    "Gluten free": r"gluten[- ]free",
    "Non-GMO": r"non[- ]gmo|nongmo",
    "Kosher": r"kosher",
    "Halal": r"halal",
    "Organic": r"organic",
}
# A plain "NSF" can mean a gluten test or a factory check, so it doesn't count as tested contents.
_TESTED = {"USP Verified": r"usp verified", "NSF Contents Certified": r"nsf contents certified"}
_SPARE = re.compile(r"replacement|cover|refill|probe|strips|cuff\b", re.I)
MIN_REVIEWS = 20  # fewer reviews than this don't decide a "best rated" pick
_SKIP = set(
    "a an and the of for with in to my me i it is on at by or some any something help best good "
    "need want show find under over below than more less supplement supplements vitamins product "
    "products that which what can you get".split()
)


class Card(BaseModel):
    sku: str
    name: str
    brand: str
    kind: Literal["supplement", "otc"]
    category: str
    size: str
    price_cents: int
    per_serving_cents: float | None
    servings: float | None
    image: str
    url: str
    amount: str  # the first thing the label lists
    rating: float | None
    reviews: int
    fsa: fsa.Fsa
    tested: list[str]
    diets: list[str]
    needs: list[str]


class Filters(BaseModel):
    q: str = Field(default="", max_length=200)
    kind: Literal["", "supplement", "otc"] = ""
    need: str = ""
    brand: str = ""
    category: str = ""
    diet: str = ""
    fsa: Literal["", "eligible", "letter", "ask"] = ""
    tested: bool = False
    max_cents: int | None = Field(default=None, gt=0)
    sort: Sort = "best"
    page: int = Field(default=1, ge=1, le=200)
    size: int = Field(default=24, ge=1, le=48)


def _words(text: str) -> list[str]:
    text = re.sub(r"\b([a-z])[- ](\d)", r"\1\2", text.lower().replace("’", "'"))
    return [w for w in re.findall(r"[a-z0-9]+", text) if w not in _SKIP]


def _stem(word: str) -> str:
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


class Store:
    def __init__(self) -> None:
        self.guide = get_guide()
        self.items: dict[str, Listing] = {p.sku: p for p in get_products().offered}
        self.cards = {sku: self._card(p) for sku, p in self.items.items()}
        self._text = {sku: self._index(p) for sku, p in self.items.items()}
        self._main = {sku: self._named_for(p) for sku, p in self.items.items()}

    def _needs(self, p: Listing) -> dict[str, str]:
        """Needs this product has real support for, with the best grade for each."""
        found: dict[str, str] = {}
        order = list(GRADES)
        for key in p.guide if p.source == "supplements" else ():
            for use in self.guide.ingredients[key].uses:
                best = found.get(use.purpose)
                if use.evidence in ("nutrient", "some") and (
                    best is None or order.index(use.evidence) < order.index(best)
                ):
                    found[use.purpose] = use.evidence
        return found

    def _named_for(self, p: Listing) -> set[str]:
        """Needs met by an ingredient in the product's own name, not by a trace in a blend."""
        named = finder.named_ingredients(p.name.lower(), self.guide) if p.guide else []
        return {
            u.purpose for k in named if k in p.guide for u in self.guide.ingredients[k].uses
            if u.evidence in ("nutrient", "some")
        }  # fmt: skip

    def _card(self, p: Listing) -> Card:
        marks = " | ".join(p.marks).lower()
        each = p.price_cents / p.servings if p.servings else None
        return Card(
            sku=p.sku, name=p.name, brand=p.brand,
            kind="supplement" if p.source == "supplements" else "otc",
            category=p.category, size=_size(p.size), price_cents=p.price_cents,
            per_serving_cents=round(each, 1) if each else None, servings=p.servings,
            image=f"/img/{p.sku}", url=f"/product/{p.sku}",
            amount=p.contains[0] if p.contains else "",
            rating=p.rating, reviews=p.reviews, fsa=fsa.rule(p),
            tested=[k for k, v in _TESTED.items() if re.search(v, marks)],
            diets=[k for k, v in _DIETS.items() if re.search(v, marks)],
            needs=list(self._needs(p)),
        )  # fmt: skip

    def _index(self, p: Listing) -> tuple[set[str], set[str]]:
        needs = " ".join(self.guide.purposes[k].name for k in self.cards[p.sku].needs)
        known = " ".join(self.guide.ingredients[k].name for k in p.guide)
        other = f"{p.category} {' '.join(p.ingredients)} {needs} {known}"
        return {_stem(w) for w in _words(f"{p.name} {p.sku}")}, {_stem(w) for w in _words(other)}

    # -- search --

    def _score(self, sku: str, words: list[str]) -> float:
        (name, other), p = self._text[sku], self.items[sku]
        score = 0.0
        for w in words:
            if w in name:
                score += 3
            elif w in other:
                score += 1.5
            elif len(w) > 2 and any(t.startswith(w) for t in name):
                score += 2
            elif len(w) > 2 and any(t.startswith(w) for t in other):
                score += 0.8
            else:
                return 0.0  # every word must match something
        # The thing itself comes before its parts ("probe covers"), blends and children's versions.
        if p.guide:
            score += len(p.guide) == 1
        elif self._head(p) in words:
            score += 1
        return score - 0.5 * p.for_children

    @staticmethod
    def _head(p: Listing) -> str:
        """The word a name is about: "Thermometer" in "Thermometer, Digital"."""
        words = _words(re.split(r"[,(]| - ", p.name)[0])
        return _stem(words[-1]) if words else ""

    def _fits(self, c: Card, f: Filters, skip: str = "") -> bool:
        return (
            (not f.kind or skip == "kind" or c.kind == f.kind)
            and (not f.need or skip == "need" or f.need in c.needs)
            and (not f.brand or skip == "brand" or c.brand == f.brand)
            and (not f.category or skip == "category" or c.category == f.category)
            and (not f.diet or skip == "diet" or f.diet in c.diets)
            and (not f.fsa or skip == "fsa" or c.fsa.status == f.fsa)
            and (not f.tested or bool(c.tested))
            and (f.max_cents is None or c.price_cents <= f.max_cents)
        )

    def matches(self, q: str) -> dict[str, float]:
        """Scores for a typed query. Falls back to needs, then to everyday words for OTC items."""
        words = [_stem(w) for w in _words(q)]
        if not words:
            return dict.fromkeys(self.cards, 0.0)
        found = {s: n for s in self.cards if (n := self._score(s, words))}
        if found:
            return found
        for purpose in finder.purposes_by_words(q.lower(), self.guide)[:1]:
            found = {s: 1.0 for s, c in self.cards.items() if purpose in c.needs}
        for n, p in enumerate(get_catalog().search(q, limit=40)):
            if p.item_number in self.cards:
                found[p.item_number] = 2.0 - n / 100
        return found

    def search(self, f: Filters) -> dict[str, Any]:
        scores = self.matches(f.q)
        pool = [self.cards[s] for s in scores]
        rows = [c for c in pool if self._fits(c, f)]
        far = 1e9
        keys = {
            "best": lambda c: (
                bool(f.need) and f.need not in self._main[c.sku],
                -scores[c.sku],
                -_strength(c),
                c.price_cents,
                c.sku,
            ),
            "price": lambda c: (c.price_cents, c.sku),
            "serving": lambda c: (c.per_serving_cents or far, c.price_cents, c.sku),
            "rating": lambda c: (-(c.rating or 0) * (c.reviews >= MIN_REVIEWS), -c.reviews, c.sku),
        }
        rows.sort(key=keys[f.sort])
        start = (f.page - 1) * f.size
        return {
            "total": len(rows),
            "items": rows[start : start + f.size],
            "facets": {k: self._facet(pool, f, k) for k in
                       ("kind", "need", "brand", "category", "diet", "fsa")},
        }  # fmt: skip

    def _facet(self, pool: list[Card], f: Filters, name: str) -> list[dict[str, Any]]:
        """Counts for one filter, with the other filters applied."""
        count: Counter[str] = Counter()
        for c in pool:
            if self._fits(c, f, skip=name):
                value = {
                    "kind": [c.kind], "need": c.needs, "brand": [c.brand],
                    "category": [c.category], "diet": c.diets, "fsa": [c.fsa.status],
                }[name]  # fmt: skip
                count.update(value)
        named = {k: p.name for k, p in self.guide.purposes.items()} if name == "need" else {}
        return [{"value": k, "label": named.get(k, k), "count": n} for k, n in count.most_common()]

    def suggest(self, q: str, limit: int = 6) -> dict[str, Any]:
        words = [_stem(w) for w in _words(q)]
        if not words:
            return {"needs": [], "items": []}
        rows = sorted(
            ((n, s) for s in self.cards if (n := self._score(s, words))),
            key=lambda r: (-r[0], -_strength(self.cards[r[1]]), r[1]),
        )
        needs = [
            {"value": k, "label": p.name}
            for k, p in self.guide.purposes.items()
            if any(w in p.name.lower() or re.search(rf"\b{w}", p.words.lower()) for w in words)
        ]
        return {"needs": needs[:3], "items": [self.cards[s] for _, s in rows[:limit]]}

    # -- one product --

    def detail(self, sku: str) -> dict[str, Any] | None:
        p = self.items.get(sku.strip().upper())
        if p is None:
            return None
        label = get_inventory().get(p.sku) if p.source == "supplements" else None
        cautions = {c for k in p.guide for c in self.guide.ingredients[k].caution}
        limits = [
            {"nutrient": n, "mg": mg, "limit_mg": self.guide.limits[n],
             "text": basket.in_units(mg), "limit": basket.in_units(self.guide.limits[n]),
             "percent": round(100 * mg / self.guide.limits[n])}
            for n, mg in p.amounts.items() if mg
        ]  # fmt: skip
        return {
            "card": self.cards[p.sku],
            "facts": [i.model_dump() for i in label.ingredients] if label else [],
            "serving_size": label.serving_size if label else "",
            "other_ingredients": label.other_ingredients if label else "",
            "ingredients": list(p.ingredients),
            "directions": p.directions,
            "warnings": p.warnings,
            "california": p.california,
            "claims": list(p.claims),
            "marks": list(p.marks),
            "evidence": self.evidence(p),
            "limits": limits,
            "ask_first": [v.name for k, v in self.guide.people.items() if k in cautions],
            "cheaper": [self.cards[c.sku] for c in get_products().cheaper(p.sku)
                        if c.sku in self.cards],
            "similar": self._similar(p),
            "label_url": p.label_url,
            "store_url": p.page_url,
            "price_date": label.price_date if label else "",
            "store": label.store if label else "HealthSpring 2026 OTC catalog",
        }  # fmt: skip

    def evidence(self, p: Listing) -> list[dict[str, str]]:
        """What NIH says each ingredient does, strongest first, in NIH's own words."""
        order, rows = list(GRADES), []
        for key in p.guide:
            entry = self.guide.ingredients[key]
            rows += [
                {"ingredient": entry.name, "need": self.guide.purposes[u.purpose].name,
                 "grade": u.evidence, "label": GRADES[u.evidence], "quote": u.quote,
                 "url": entry.url}
                for u in entry.uses
            ]  # fmt: skip
        return sorted(rows, key=lambda r: order.index(r["grade"]))[:24]

    def _similar(self, p: Listing) -> list[Card]:
        mine = set(p.guide)
        rows = [
            c for s, c in self.cards.items()
            if s != p.sku and c.kind == self.cards[p.sku].kind
            and (mine & set(self.items[s].guide) if mine else c.category == p.category)
        ]  # fmt: skip
        rows.sort(
            key=lambda c: (abs(len(self.items[c.sku].guide) - len(mine)), -_strength(c), c.sku)
        )
        return rows[:4]

    @cached_property
    def needs(self) -> list[dict[str, Any]]:
        count = Counter(n for c in self.cards.values() for n in c.needs)
        return [
            {"value": k, "label": p.name, "count": count[k]}
            for k, p in self.guide.purposes.items()
            if count[k]
        ]


def _size(text: str) -> str:
    """The label database's wording, made readable."""
    return "" if text == "N/A" else text.replace("Gummy(ies)", "Gummies")


def _strength(c: Card) -> float:
    """Orders equal matches: a rating counts for more when many people gave it."""
    return (c.rating or 0) * c.reviews / (c.reviews + 50) + (0.5 if c.tested else 0)


# ---- Guided picks -----------------------------------------------------------------------------


class Choice(BaseModel):
    tag: str
    why: str
    card: Card


class Picks(BaseModel):
    status: str  # ok, held, refer, emergency, none, blocked
    text: str
    choices: list[Choice] = Field(default_factory=list)
    sources: list[dict[str, str]] = Field(default_factory=list)
    held: list[dict[str, str]] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)  # a kind of pick we could not fill
    ask: str = ""


def _tiers(cards: list[Card]) -> tuple[list[Choice], list[str]]:
    """Three different answers from fixed rules: lowest cost, best rated, and tested contents."""
    choices: list[Choice] = []
    missing: list[str] = []

    def take(tag: str, rows: list[Card], why: str) -> None:
        taken = {c.card.sku for c in choices}
        for c in rows:
            if c.sku not in taken:
                choices.append(Choice(tag=tag, why=why.format(c=c, each=_each(c)), card=c))
                return

    priced = sorted((c for c in cards if c.per_serving_cents),
                    key=lambda c: (c.per_serving_cents or 0, c.sku))  # fmt: skip
    rated = sorted((c for c in cards if c.rating and c.reviews >= MIN_REVIEWS),
                   key=lambda c: (-_strength(c), c.sku))  # fmt: skip
    tested = sorted((c for c in cards if c.tested),
                    key=lambda c: (c.per_serving_cents or 1e9, c.sku))  # fmt: skip
    take("Lowest cost", priced, "{each} a serving, the least of the matches")
    take("Best rated", rated, "{c.rating} out of 5 from {c.reviews:,} reviews on the store's page")
    take("Contents tested", tested, "The label carries an independent seal")
    if choices and not tested:
        missing.append("No match here has a USP or NSF seal for tested contents.")
    for c in choices:
        if c.tag == "Contents tested":
            c.why = f"The label says {' and '.join(c.card.tested)}"
    return choices, missing


def _named_after(name: str) -> set[str]:
    guide = get_guide()
    return {guide.ingredients[k].name for k in finder.named_ingredients(name.lower(), guide)}


def _each(c: Card) -> str:
    cents = c.per_serving_cents or 0
    return f"{cents:.1f}¢" if 0 < cents < 10 else format_cents(round(cents)) if cents else ""


_OTC = re.compile(
    r"head ?ache|migraine|fever|\bpain\b|sore (?:back|muscle|neck|throat)|stuffy|runny|congest|"
    r"sneez|allerg(?!ic to)|hay ?fever|itch|heart ?burn|acid reflux|indigestion|antacid|\bgas\b|"
    r"diarrh|laxative|hemorrhoid|cough|band-?aid|bandage|first aid|gauze|cut\b|blister|"
    r"blood pressure (?:monitor|cuff)|thermometer|\btest strips?|lancet|athlete'?s foot|wart|"
    r"lice|motion sick|car ?sick|quit smoking|nicotine|sunscreen|sunburn|eye drops|dry eyes|"
    r"ear ?wax|denture|toothpaste|tooth|brace|knee support|cold sore|heating pad|yeast",
    re.I,
)


def is_otc(text: str) -> bool:
    return bool(_OTC.search(text.replace("’", "'"))) and "joint" not in text.lower()


def recommend(
    store: Store, question: str, about_me: str = "", diet: str = "", max_cents: int | None = None
) -> Picks:
    """Up to three picks for a need, with the reason for each, and what was held back."""
    if not about_me.strip() and question in {n["label"] for n in store.needs}:
        return _common(question, diet, max_cents).model_copy(deep=True)
    return _recommend(store, question, about_me, diet, max_cents)


@lru_cache(maxsize=256)
def _common(question: str, diet: str, max_cents: int | None) -> Picks:
    """Kept for the shop's own need names only, so nothing a person typed is ever kept."""
    return _recommend(get_store(), question, "", diet, max_cents)


def _recommend(
    store: Store, question: str, about_me: str, diet: str, max_cents: int | None
) -> Picks:
    if is_otc(question):
        return _otc(store, question, about_me, max_cents)
    if _MULTI.search(question):
        return _multi(store, question, about_me, diet, max_cents)
    found = finder.find(question, about_me, use_model=False, limit=2000)
    held = [h.model_dump() for h in found.held]
    sources = [
        {**s.model_dump(include={"name", "purpose", "quote", "url"}), "grade": s.evidence,
         "label": GRADES.get(s.evidence, "")}
        for s in found.sources
    ]  # fmt: skip
    # A pick must be named after an ingredient we cite. Otherwise a sweet with a little vitamin D
    # could win "best for bones".
    cited = {s.name for s in found.sources}
    cards = [
        store.cards[o.sku]
        for o in found.offers
        if o.sku in store.cards and (not cited or cited & _named_after(store.items[o.sku].name))
    ]
    if diet:
        cards = [c for c in cards if diet in c.diets]
    if max_cents:
        cards = [c for c in cards if c.price_cents <= max_cents]
    if found.status in ("refer", "emergency", "blocked"):
        return Picks(status=found.status, text=found.text, sources=sources, held=held)
    if not cards and not held and found.status == "none":
        other = _otc(store, question, about_me, max_cents)
        return other if other.choices or other.held else Picks(status="none", text=found.text)
    choices, missing = _tiers(cards)
    picked = {n for c in choices for n in _named_after(c.card.name)}
    sources.sort(key=lambda s: s["name"] not in picked)  # what we picked first, then the rest
    if choices:
        text = f"I found {len(choices)} good {'match' if len(choices) == 1 else 'matches'}."
    elif held:
        text = "I'm holding these back until you've asked a pharmacist or doctor."
    else:
        text = "Nothing here fits all of that. Try a higher budget or fewer filters."
    return Picks(
        status="ok" if choices else "held" if held else "none", text=text, choices=choices,
        sources=sources, held=held, missing=missing if choices else [], ask=found.ask,
    )  # fmt: skip


_MULTI = re.compile(r"\bmulti-?\s?(?:vitamins?|minerals?)?\b", re.I)


def _multi(store: Store, question: str, about_me: str, diet: str, max_cents: int | None) -> Picks:
    """A multivitamin has no single NIH use to match, so it is found by name and then checked."""
    if stopped := finder.stop(f"{question}. {about_me}", get_guide()):
        return Picks(status=stopped.status, text=stopped.text)
    f = Filters(q="multivitamin", kind="supplement", diet=diet, max_cents=max_cents, size=48)
    good, held = [], []
    for c in store.search(f)["items"]:
        found = cart.review([c.sku], about_me)
        if found.verdict == "ok":
            good.append(c)
        else:
            why = found.problems[0]
            held.append({"name": c.name, "why": why.text, "quote": why.quote, "url": why.url})
    choices, missing = _tiers(good)
    text = f"I found {len(choices)} good matches." if choices else (
        "I'm holding these back until you've asked a pharmacist or doctor."
    )  # fmt: skip
    return Picks(
        status="ok" if choices else "held", text=text, choices=choices, missing=missing,
        held=held[:2],
        ask="" if about_me.strip() else "Do you take any medicines, or have a health condition?",
    )  # fmt: skip


def _otc(store: Store, question: str, about_me: str, max_cents: int | None) -> Picks:
    guide = get_guide()
    if stopped := finder.stop(f"{question}. {about_me}", guide):
        return Picks(status=stopped.status, text=stopped.text)
    rows = [
        store.cards[p.item_number]
        for p in get_catalog().search(question, limit=14)
        if p.item_number in store.cards
    ]
    if not _SPARE.search(question):
        rows = [c for c in rows if not _SPARE.search(c.name)]
    if rows and rows[0].category == "Diagnostics":  # not a cold medicine "for blood pressure"
        rows = [c for c in rows if c.category == "Diagnostics"]
    if max_cents:
        rows = [c for c in rows if c.price_cents <= max_cents]
    good: list[Card] = []
    held: list[dict[str, str]] = []
    for c in rows:
        result = cart.review([c.sku], about_me)
        if result.verdict == "ok":
            good.append(c)
        elif about_me.strip():
            why = result.problems[0]
            held.append({"name": c.name, "why": why.text, "quote": why.quote, "url": why.url})
    # One of each active ingredient, so the choices are really different.
    picked: dict[str, Card] = {}
    # A single active ingredient comes before a mix, which adds medicines nobody asked for.
    for c in sorted(good, key=lambda c: (len(store.items[c.sku].ingredients) > 1, rows.index(c))):
        made_of = ", ".join(sorted(store.items[c.sku].ingredients)).lower() or c.sku
        picked.setdefault(made_of, c)
    choices = []
    for c in list(picked.values())[:3]:
        made_of = ", ".join(store.items[c.sku].ingredients)
        why = f"Active ingredient: {made_of}" if made_of else f"{c.category}, {c.size}"
        choices.append(Choice(tag=c.category, why=why, card=c))
    ask = ""
    if not about_me.strip() and any(store.items[x.card.sku].ingredients for x in choices):
        ask = "Do you take any medicines, or have allergies or a health condition?"
    if choices:
        text = f"Here {'is 1 option' if len(choices) == 1 else f'are {len(choices)} options'}."
    elif held:
        text = "I'm holding these back until you've asked a pharmacist or doctor."
    else:
        text = "I didn't find a match in this shop."
    return Picks(
        status="ok" if choices else "held" if held else "none",
        text=text, choices=choices, held=held[:3], ask=ask,
    )  # fmt: skip


@lru_cache(maxsize=1)
def get_store() -> Store:
    return Store()
