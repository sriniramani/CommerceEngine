"""Answer a nutrition question from the textbook graph, with the page every statement comes from.

1. Gate      the same rules as the supplement graph: no emergencies, pregnancy, children,
             treating a disease or personal doses. A question about a daily amount gets the
             general amount.
2. Link      find the nutrients, groups of people and points (such as "anemia") in the question.
3. Walk      choose the links the question asks for, and follow them one or two steps:
             group -> nutrient -> food, point <- nutrient, or nutrient <- what blocks it.
4. Read      with no link to follow, search the book's text by words and by meaning, and quote it.
5. Products  only when asked for, as what they contain. Never next to what a shortage can cause.

Fixed rules write every sentence. No model is called, except to embed the question in step 4.
"""

from __future__ import annotations

import logging
import re

from pydantic import BaseModel, Field

from src import tracing
from src.products import get_products
from src.security.pii_redactor import redact_pii
from src.supplements import evidence, finder, sources
from src.supplements.graph import get_graph, ingredients_in, names, taking
from src.supplements.graph_rag import _PERSONAL, Answer, Asked, _Walk, gate
from src.supplements.models import get_guide
from src.supplements.nutrition import (
    SAYS,
    Fact,
    Seen,
    allergy_words,
    get_nutrition,
    suits,
)
from src.supplements.nutrition_text import sentences

logger = logging.getLogger(__name__)
BOOK = "Human Nutrition: 2020 Edition"
NOTICE = (
    f"Quotes are from {BOOK}, University of Hawaiʻi at Mānoa, CC BY 4.0. This is general "
    "information, not medical advice."
)
PAGES_NOTICE = "This is general information, not medical advice."
NEAR = 0.45  # a passage must be this close in meaning, or hold most of the question's words


class Quote(BaseModel):
    number: int
    text: str
    page: int
    section: str = ""


class Amount(BaseModel):
    nutrient: str
    who: str
    amount: str
    basis: str
    source: str
    url: str


class FoodRow(BaseModel):
    nutrient: str
    food: str
    serving: str
    amount: str
    page: int


class BookAnswer(Answer):
    intent: str = ""
    quotes: list[Quote] = Field(default_factory=list)
    amounts: list[Amount] = Field(default_factory=list)
    foods: list[FoodRow] = Field(default_factory=list)
    seen: list[Seen] = Field(default_factory=list)  # for sale elsewhere; we can't vouch for these
    notice: str = NOTICE


_INTENTS = (
    ("read", r"difference between|\bexplain\b|\bhow (?:does|do|is|are) (?!.*(?:help|block|stop))"),
    ("products", r"\bproducts?\b|\bbuy\b|\bsell\b|\bin stock\b|\bcarry\b|which supplements?|"
                 r"supplements? (?:with|that (?:have|contain))|do you have"),
    ("amount", r"how (?:much|many)\b|\brda\b|daily (?:amount|value|intake|need)|requirements?\b|"
               r"recommended (?:amount|intake)|(?:per|a|each|every) day"),
    ("uptake", r"absor\w+|uptake|\binterfer\w+|\bblocks?\b|take in\b|get more .* from|"
               r"(?:taken?|eat|eaten|go) (?:together|with)"),
    ("foods", r"\bfoods?\b|\bsources?\b|\b(?:rich|high) in\b|\beat\b|\bdiet\b|\bmeals?\b|"
              r"where (?:can|do) i get|contains? (?:the )?most"),
    ("excess", r"too much|\bexcess\w*|\btoxic\w*|high doses?|side effects?|upper limit|harmful"),
    ("lack", r"deficien\w+|\black\w*|\blow\b|"
        r"(?:not|n't) (?:get |getting |have |having )?enough|too little|shortage|without"),
)  # fmt: skip
_AGE = re.compile(r"\b(?:age[d]?:? ?|i(?:'m| am) )?(\d{2,3})(?:[- ]years?[- ]old|\b)", re.I)


class Link(BaseModel):
    nutrients: list[str]
    groups: list[str]
    points: list[str]
    intent: str
    sex: str = ""
    age: int | None = None


def nutrients_in(text: str) -> list[str]:
    """Nutrients and components in the text, by the shared names first, then the book's extra ones.
    "Whey protein" is whey, not protein."""
    book, low = get_nutrition(), text.lower().replace("’", "'")
    found = [k for k in ingredients_in(low) if k in book.names]
    for k in found:
        low = re.sub(book.names[k][1], " ", low)
    low = re.sub(r"(?:whey|soy|egg|milk|casein)[a-z ]{0,7} protein", " ", low)
    return found + [k for k, (_, words) in book.names.items()
                    if k not in found and re.search(words, low)]  # fmt: skip


def link(question: str, about_me: str = "") -> Link:
    book, low = get_nutrition(), question.lower().replace("’", "'")
    told = f"{low}. {about_me.lower()}"
    nutrients = nutrients_in(low)
    groups = [k for k, g in book.groups.items() if re.search(rf"\b(?:{g.words})\b", low)]
    points = [k for k, p in book.points.items() if re.search(rf"\b(?:{p.words})\b", low)]
    intent = next((name for name, words in _INTENTS if re.search(words, low)), "about")
    if intent in ("lack", "excess", "foods", "about", "amount") and groups and not nutrients:
        intent = "group"
    elif intent in ("about", "lack") and groups and nutrients:
        intent = "short"
    elif not nutrients and points:
        intent = "point"
    elif intent == "uptake" and "lactose" in low:
        intent = "about"
    sex = ("woman" if re.search(r"\b(?:wom[ae]n|females?|lady|ladies)\b", told) else
           "man" if re.search(r"\b(?:m[ae]n|males?)\b", told) else "")  # fmt: skip
    ages = [int(a) for a in _AGE.findall(told) if 19 <= int(a) <= 120]
    return Link(nutrients=nutrients[:3], groups=groups, points=points, intent=intent, sex=sex,
                age=ages[0] if ages else None)  # fmt: skip


class _Write:
    """One answer being put together."""

    def __init__(self, asked: Link, question: str, about_me: str) -> None:
        self.question = question.lower()
        self.book, self.asked, self.walk = get_nutrition(), asked, _Walk()
        self.lines: list[str] = []
        self.quotes: list[Quote] = []
        self.amounts: list[Amount] = []
        self.foods: list[FoodRow] = []
        self.seen: list[Seen] = []
        self.skus: list[str] = []
        self.allergies, self.said = allergy_words(about_me)
        told = f"{about_me} " + " ".join(asked.groups)
        self.diet = next((d for d in ("vegan", "vegetarian") if d in told.lower()), "everything")

    def name(self, key: str) -> str:
        return self.book.names[key][0]

    def quote(self, text: str, page: int, section: str = "") -> int:
        """The number of this quote. The same words are quoted once."""
        for q in self.quotes:
            if q.text == text:
                return q.number
        self.quotes.append(
            Quote(number=len(self.quotes) + 1, text=text, page=page, section=section)
        )
        return len(self.quotes)

    def nutrient(self, key: str) -> str:
        return self.walk.node("ingredient", key, self.name(key))

    def fact(self, f: Fact, other: str = "ingredient") -> int:
        """Add one link to the picture and its quote. Returns the quote's number."""
        n = self.quote(f.quote, f.page)
        start = self.nutrient(f.of)
        if f.kind == "note":
            return n
        if f.kind == "short":
            end = self.walk.node("group", f.to, self.book.groups[f.to].name)
        elif f.kind in ("helps", "blocks"):
            end = self.nutrient(f.to)
            start = self.walk.node("helper", f.of, self.name(f.of))
            if other == f.of:  # the question is about the helper, so it takes the middle column
                start, end = self.nutrient(f.of), self.walk.node("helper", f.to, self.name(f.to))
        else:
            end = self.walk.node("point", f.to, f.to)
        says = SAYS[f.kind]
        self.walk.edge(start, end, says, f"{BOOK}, p. {f.page}", quote=f.quote,
                       url=self.book.about["url"],
                       warns=f.kind in ("lack", "excess", "blocks"))  # fmt: skip
        to = self.name(f.to) if f.kind in ("helps", "blocks") else (
            self.book.groups[f.to].name if f.kind == "short" else f.to
        )  # fmt: skip
        self.walk.paths.append(f"{self.name(f.of)} {says} {to.lower()} (page {f.page})")
        return n

    def say(self, facts: list[Fact]) -> bool:
        """One line for each kind of link from a nutrient."""
        for kind in dict.fromkeys(f.kind for f in facts):
            rows = [f for f in facts if f.kind == kind]
            marks = "".join(f" [{n}]" for n in dict.fromkeys(self.fact(f) for f in rows))
            if kind == "note":
                self.lines += [f'"{f.quote}" [{self.fact(f)}]' for f in rows]
                continue
            to = [
                self.book.groups[f.to].name if kind == "short"
                else self.name(f.to) if kind in ("helps", "blocks") else f.to
                for f in rows
            ]  # fmt: skip
            name = self.name(rows[0].of)
            start = {
                "lack": f"Too little {_low(name)} can lead to",
                "excess": f"Too much {_low(name)} can lead to",
            }.get(kind, f"{name} {SAYS[kind]}")
            self.lines.append(f"{start} {_and(to)}.{marks}")
        return bool(facts)

    def food(self, key: str, most: int = 6) -> bool:
        rows = [f for f in self.book.foods(key)
                if suits(f.name, f.kind, self.diet, self.allergies, self.said)]  # fmt: skip
        for f in rows[:most]:
            amount = f"{f.amount:,g} {f.unit}"
            self.foods.append(FoodRow(nutrient=self.name(key), food=f.name, serving=f.serving,
                                      amount=amount, page=f.page))  # fmt: skip
            node = self.walk.node("food", f.name, f"{f.name}, {f.serving}")
            self.walk.edge(self.nutrient(key), node, f"is in: {amount}", f"{BOOK}, p. {f.page}")
            self.walk.paths.append(
                f"{f.name} ({f.serving}) holds {amount} of {_low(self.name(key))} (page {f.page})"
            )
        if rows:
            diet = f" that suit a {self.diet} diet" if self.diet != "everything" else ""
            top = _and([f"{f.name.lower()} ({f.amount:,g} {f.unit} in {f.serving})"
                        for f in rows[:3]])  # fmt: skip
            self.lines.append(f"Foods with the most {_low(self.name(key))}{diet}: {top}.")
        return bool(rows)

    def target(self, key: str) -> bool:
        rows = self.book.targets(key)
        sex, age = self.asked.sex, self.asked.age
        rows = [t for t in rows if (not sex or t.sex == sex)
                and (age is None or t.from_age <= age <= t.to_age)]  # fmt: skip
        said = []
        for s in ("woman", "man"):
            mine = [t for t in rows if t.sex == s]
            for t in mine:
                same = [x for x in mine if x.amount == t.amount]
                if t is not same[0]:
                    continue
                high = "up" if same[-1].to_age > 100 else f"to {same[-1].to_age}"
                who = f"{'Women' if s == 'woman' else 'Men'} {t.from_age} and up"
                if high != "up":
                    who = f"{'Women' if s == 'woman' else 'Men'} {t.from_age} {high}"
                self.amounts.append(Amount(nutrient=self.name(key), who=who, amount=t.text,
                                           basis=t.basis, source=t.source, url=t.url))  # fmt: skip
                said.append(f"{who}: {t.text}")
        if said:
            self.nutrient(key)
            self.lines.append(
                f"{self.name(key)} a day, from food and everything else. {'. '.join(said)}."
            )
        return bool(said)

    def products(self, key: str, person: finder.Person) -> bool:
        """Products that hold it, cheapest first. What they contain, and nothing on what it does."""
        held, guide = finder.held(), get_guide()
        listings = get_products()
        rows, kept_back = [], 0
        for p in get_graph().products.get(key, []):
            item = listings.get(p.sku)
            if item is None or item.blocked or p.for_children or not p.in_stock or p.sku in held:
                continue
            if (
                finder.allergen(p, person)
                or any(person.flags & set(guide.ingredients[k].caution) for k in p.guide)
                or any(finder.listed(k, person) for k in get_graph().contents[p.sku])
            ):
                kept_back += 1
                continue
            rows.append((len(p.ingredients), p.price_cents, p.sku))
        for _, _, sku in sorted(rows)[:4]:
            self.skus.append(sku)
            title = listings.items[sku].name
            node = self.walk.node("product", sku, title)
            self.walk.edge(self.nutrient(key), node, "is in", "NIH label database")
            self.walk.paths.append(f"{title} contains {_low(self.name(key))}")
        if rows:
            many = f"{len(rows)} products we hold contain" if len(rows) > 1 else "One holds"
            self.lines.append(f"{many} {_low(self.name(key))}.")
        elif not kept_back and (found := self.book.seen(key)):
            self.seen.append(found)
            self.lines.append(
                f"We hold no {_low(self.name(key))} product with a label we could check. A web "
                f"search on {self.book.about['seen_on']} found {found.name} for sale."
            )
        elif not kept_back:
            self.lines.append(f"I have no {_low(self.name(key))} product to show.")
        if kept_back:
            self.lines.append(
                f"I held back {kept_back} because of what you told us. Ask a pharmacist first."
            )
        return True


def _low(name: str) -> str:
    """A name inside a sentence: "iron", but "vitamin C" and "NADH"."""
    return name[0].lower() + name[1:] if name[1:2].islower() else name


def _and(names: list[str]) -> str:
    low = [_low(n) for n in dict.fromkeys(names)]
    return low[0] if len(low) == 1 else f"{', '.join(low[:-1])} and {low[-1]}"


def ask(question: str, about_me: str = "") -> BookAnswer:
    """Answer one nutrition question from the book."""
    given = {"question": redact_pii(question).redacted_text}
    with tracing.span("nutrition.graph_rag", "agent", given) as step:
        answer = _ask(question[:500], about_me[:500])
        if answer.status in ("answered", "no_evidence"):
            keys = [k for k in link(question, about_me).nutrients if k in names()]
            keys = keys or ingredients_in(question.lower())
            sources.add_to(answer, question, keys, taking(f"{question}. {about_me}"))
            if answer.status == "no_evidence" and answer.official:
                answer.status = "answered"
                answer.text = f"{BOOK} has nothing on this. These official pages do."
                answer.notice = PAGES_NOTICE
        step.output = {"status": answer.status, "intent": answer.intent, "steps": answer.steps,
                       "pages": [q.page for q in answer.quotes]}  # fmt: skip
    return answer


def _ask(question: str, about_me: str) -> BookAnswer:
    question = redact_pii(question).redacted_text
    asked = link(question, about_me)
    # "How much iron do I need" gets the amount for everyone that age. It isn't a personal dose.
    general = asked.intent == "amount" and asked.nutrients and _PERSONAL.search(question)
    plain = _PERSONAL.sub("how much", question) if general else question
    if stopped := gate(plain, about_me, Asked()):
        return BookAnswer(
            status=stopped.status, text=stopped.text, steps=[f"Gate: {stopped.status}"]
        )
    book, out = get_nutrition(), _Write(asked, question, about_me)
    names = [out.name(k) for k in asked.nutrients] + asked.groups + asked.points
    steps = ["Gate: allowed", f"Link: {', '.join(names) or 'nothing known'}",
             f"Walk: {asked.intent}"]  # fmt: skip
    walk = _WALKS.get(asked.intent)
    done = walk(out, about_me) if names and walk else False
    if walk and not done and asked.nutrients and asked.intent != "about":
        done = _about(out, about_me)
    search = "links"
    if not done or (asked.intent == "amount" and asked.groups):
        search = _read(out, question)
        steps.append(f"Read: {len(out.quotes)} passages, by {search}")
    if general:
        out.lines.append(
            "That is the amount for most healthy adults, not a dose for you. A pharmacist can say "
            "whether you need a supplement."
        )
    if not out.lines:
        return BookAnswer(
            status="no_evidence", intent="read", steps=steps,
            text=f"I found nothing on this in {BOOK}, so I can't say.",
        )  # fmt: skip
    offers = [finder._offer(p, get_guide()) for p in get_graph_products(out.skus)]
    # A nutrient that no link ended up using would be a box with nothing attached.
    linked = {x for e in out.walk.edges for x in (e.start, e.end)}
    if offers:
        out.lines.append("This says what they contain, not that you need one.")
    return BookAnswer(
        status="answered", intent=asked.intent if done else "read", text="\n".join(out.lines),
        nodes=[n for n in out.walk.nodes.values() if n.id in linked],
        edges=out.walk.edges, paths=out.walk.paths,
        quotes=out.quotes, amounts=out.amounts, foods=out.foods, seen=out.seen, offers=offers,
        steps=[*steps, f"Answer: {len(out.quotes)} quotes, {len(out.foods)} foods"], search=search,
        notice=f"{NOTICE} {finder.NOTICE}" if offers or out.seen else NOTICE,
        notes=[f"Daily amounts: {book.about['targets']}."] if out.amounts else [],
    )  # fmt: skip


def get_graph_products(skus: list[str]) -> list:
    from src.supplements.models import get_inventory

    return [p for s in skus if (p := get_inventory().get(s))]


# ---- One walk for each kind of question ----------------------------------------------------------


def _about(out: _Write, about_me: str) -> bool:
    found = False
    for k in out.asked.nutrients:
        found |= out.say(out.book.facts(k, "does", "note"))
    return found


def _amount(out: _Write, about_me: str) -> bool:
    found = any([out.target(k) for k in out.asked.nutrients])
    if found and out.asked.groups:
        who = _and([out.book.groups[g].name for g in out.asked.groups])
        out.lines.append(
            f"That is for healthy adults in general. {who[0].upper()}{who[1:]} may need another "
            "amount."
        )
    return found


def _short(out: _Write, about_me: str) -> bool:
    """Why one group runs short of one nutrient."""
    rows = [
        f
        for k in out.asked.nutrients
        for f in out.book.facts(k, "short")
        if f.to in out.asked.groups
    ]
    for f in rows:
        out.lines.append(f'"{f.quote}" [{out.fact(f)}]')
    return bool(rows)


def _foods(out: _Write, about_me: str) -> bool:
    found = any([out.food(k) for k in out.asked.nutrients])
    for k in out.asked.nutrients:
        if found:
            _helpers(out, k)
        elif notes := out.book.facts(k, "note"):
            found = out.say(notes)
    return found


def _helpers(out: _Write, key: str, *kinds: str) -> bool:
    """What raises or lowers the uptake of this nutrient."""
    kinds = kinds or ("helps", "blocks")
    found = out.book.into(key, *kinds)
    for kind in kinds:
        if rows := [f for f in found if f.kind == kind]:
            marks = "".join(f" [{n}]" for n in dict.fromkeys(out.fact(f) for f in rows))
            does = {"helps": "help the body take in", "blocks": "can block the uptake of"}[kind]
            many = _and([out.name(f.of) for f in rows])
            does = "helps the body take in" if len(rows) == 1 and kind == "helps" else does
            out.lines.append(f"{many[0].upper()}{many[1:]} {does} {_low(out.name(key))}.{marks}")
    return bool(found)


def _uptake(out: _Write, about_me: str) -> bool:
    keys = out.asked.nutrients
    both = [f for k in keys for f in out.book.facts(k, "helps", "blocks") if f.to in keys]
    if both:  # the question names both ends of a link
        for f in both:
            mark = out.fact(f)
            out.lines.append(f"{out.name(f.of)} {SAYS[f.kind]} {_low(out.name(f.to))}. [{mark}]")
        return True
    blocks = re.search(r"block|interfer|reduc|lower", out.question)
    kinds = ("blocks",) if blocks else ("helps", "blocks")
    found = any([_helpers(out, k, *kinds) for k in keys])
    for k in keys:
        rows = out.book.facts(k, *kinds)
        for f in rows:
            mark = out.fact(f, k)
            out.lines.append(f"{out.name(k)} {SAYS[f.kind]} {_low(out.name(f.to))}. [{mark}]")
        found |= bool(rows)
    return found


def _sides(kind: str):
    def walk(out: _Write, about_me: str) -> bool:
        found = False
        for k in out.asked.nutrients:
            rows = out.book.facts(k, kind)
            found |= out.say(rows)
            limit = get_guide().limits.get(get_guide().limited(out.name(k)))
            if kind == "excess" and limit:
                from src.basket import in_units

                out.lines.append(
                    f"The adult daily limit we use for {_low(out.name(k))} is {in_units(limit)}."
                )
                found = True
            if kind == "lack" and rows:
                out.say(out.book.facts(k, "short"))
        return found

    return walk


def _group(out: _Write, about_me: str) -> bool:
    """Who runs short, of what, and the foods that hold it."""
    found = False
    for g in out.asked.groups:
        rows = out.book.into(g, "short")
        if not rows:
            continue
        found = True
        marks = "".join(f" [{n}]" for n in dict.fromkeys(out.fact(f) for f in rows))
        who = out.book.groups[g].name
        out.lines.append(f"{who} often run short of {_and([out.name(f.of) for f in rows])}.{marks}")
        for f in rows[:5]:
            out.food(f.of, 2)
    return found


def _point(out: _Write, about_me: str) -> bool:
    """From a sign or a function back to the nutrients."""
    found = False
    for p in out.asked.points:
        for kind in ("does", "lack", "excess"):
            if rows := out.book.into(p, kind):
                found = True
                marks = "".join(f" [{n}]" for n in dict.fromkeys(out.fact(f) for f in rows))
                many = _and([out.name(f.of) for f in rows])
                start = {"does": "Needed for", "lack": "Too little can lead to",
                         "excess": "Too much can lead to"}[kind]  # fmt: skip
                out.lines.append(f"{start} {_low(p)}: {many}.{marks}")
                if kind == "lack":
                    out.lines.append(
                        "Other causes are possible. Only a clinician can tell which one it is."
                    )
    out.lines = list(dict.fromkeys(out.lines))
    return found


def _products(out: _Write, about_me: str) -> bool:
    person = finder.read_person(finder.as_sentence(about_me) or "", get_guide())
    if person.unknown and out.asked.nutrients:
        out.lines.append(
            f"I can't check {', '.join(person.unknown)} against these products. Please ask a "
            "pharmacist before you choose one."
        )
        return True
    return any([out.products(k, person) for k in out.asked.nutrients])


_WALKS = {
    "about": _about, "amount": _amount, "foods": _foods, "uptake": _uptake, "group": _group,
"short": _short,
    "point": _point, "products": _products, "lack": _sides("lack"), "excess": _sides("excess"),
}  # fmt: skip


# ---- Reading the book's text ---------------------------------------------------------------------

_SKIP = set(
    "about also and any are because been between body book but can cause causes could did "
    "does done for from get good had has have how into its know less like make many may mean "
    "means more most much need needs not one people person should some such tell than that "
    "the their them then there these they this those use used very was were what when where "
    "which who why will with work works would you your explain difference kind kinds thing "
    "things happen happens".split()
)


_TORN = re.compile(r"Illustrated|Image by|Figure|[a-z\d]")


def _terms(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z]{3,}", text.lower()) if w not in _SKIP]


def _stem(word: str) -> str:
    return re.sub(r"(?:ing|ion|ed|es|s|e)$", "", word) if len(word) > 4 else word


def _read(out: _Write, question: str) -> str:
    """Quote the best passages. Returns how they were found."""
    terms = _terms(question)
    by_words, near, how = out.book.by_words(terms), [], "words"
    close: dict[int, float] = {}
    if finder.meaning_search() and (stored := out.book.vectors):
        ids, matrix = stored
        try:
            scores = matrix @ evidence._embedded(question)
            close = {i: float(s) for i, s in zip(ids, scores, strict=True)}
            near = sorted(close, key=lambda i: -close[i])[:30]
            how = "words and meaning"
        except Exception as e:  # the network or the key; words still work
            logger.warning("Embedding failed (%s). Searching by words only.", type(e).__name__)
    want = {_stem(t) for t in terms}
    best = max(close.values(), default=0)
    for p in out.book.passages(evidence.fuse(by_words, near)[:12]):
        have = {_stem(t) for t in _terms(f"{p.section} {p.text}")}
        share = len(want & have) / len(want) if want else 0
        # Words alone must nearly all be there. Meaning alone must be close.
        if share < (0.3 if close.get(p.id, 0) >= NEAR else 0.99 if len(want) < 4 else 0.75):
            continue
        if out.quotes and close.get(p.id, best) < best - 0.08:
            continue  # much weaker than the best one
        out.quote(_window(p.text, want), p.page, p.section)
        if len(out.quotes) == 3:
            break
    if out.quotes:
        if not out.lines:
            out.lines.append("These passages in the book come closest to your question.")
        out.lines += [f'"{q.text}" [{q.number}]' for q in out.quotes]
    return how


def _window(text: str, want: set[str], size: int = 3) -> str:
    """The run of up to three whole sentences that holds the most of the question's words."""
    rows = sentences(text)
    runs = [rows[i : i + size] for i in range(max(1, len(rows) - size + 1))]

    def score(run: list[str]) -> int:
        """Words found, less the lines that describe a picture or start in mid-sentence."""
        torn = sum(bool(_TORN.match(r)) for r in run)
        return len(want & {_stem(t) for t in _terms(" ".join(run))}) - torn

    return " ".join(max(runs, key=score))
