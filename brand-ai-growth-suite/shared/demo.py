"""Simulated services for ``--mode dry-run``. No network, no cost, the same result every time.

Every competitor, page, answer and address here is invented and uses the reserved ``.example``
domain. The scores, rules, judge loop and queue around them are the real ones. Some first drafts
contain a deliberate mistake, so a dry run shows drafts being caught and rewritten.
"""

from __future__ import annotations

import json
import zlib
from functools import cache
from typing import Any, TypeVar

from pydantic import BaseModel
from sqlalchemy import create_engine, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from shared import db, pages, sites
from shared.config import Settings
from shared.net import CallError
from shared.schemas import (
    Answer,
    Competitor,
    FaqItem,
    Hit,
    ProductAttributes,
    ScrapedPage,
    SearchResult,
)
from shared.services import Services

T = TypeVar("T", bound=BaseModel)
RIVALS = ("Rivalo", "Nutramock", "Sampleton")
MARK = "(simulated)"


def _dice(*parts: str) -> int:
    return zlib.crc32("|".join(parts).encode())


def _slug(text: str) -> str:
    return "-".join(text.lower().split())


def _topic(query: str) -> str:
    """The product words left after taking off what the programs add to a search."""
    text = query.lower().split('" ')[-1]
    for extra in ("best third-party tested", "best seller", "trending", "best", "buy",
                  "official site", "what is", "chatgpt ads example", "facebook ad examples hooks",
                  "supplement"):  # fmt: skip
        text = text.replace(extra, " ")
    return " ".join(text.split())


def _rivals(topic: str) -> list[str]:
    first = _dice(topic) % len(RIVALS)
    return [*RIVALS[first:], *RIVALS[:first]]


def _url(rival: str, topic: str) -> str:
    return f"https://www.{rival.lower()}.example/products/{_slug(topic)}"


# --- the web ----------------------------------------------------------------------------


def _filler(words: int) -> str:
    base = (
        "this simulated answer stands in for the text a real store would show under the "
        "question so that the audit has something of a realistic length to count"
    ).split()
    return " ".join((base * 4)[:words]).capitalize() + "."


def rival_page(rival: str, topic: str) -> str:
    """A page with some strengths and some gaps, chosen by name so it never changes."""
    has = [_dice(rival, topic, str(n)) % 100 for n in range(9)]
    price = f"{18 + _dice(rival, topic) % 25}.99"
    questions = [f"What does {topic} do?", f"Can I take {topic} every day?",
                 f"How do I compare {topic} products?", f"When should I take {topic}?",
                 f"Which {topic} should I buy?"][: 2 + has[0] % 4]  # fmt: skip
    body = [f"{topic.capitalize()} by {rival} {MARK}. {_filler(30)}", "", "## Why people choose it",
            "", _filler(40), ""]  # fmt: skip
    for n, q in enumerate(questions):
        body += [f"## {q}", "", _filler(48 if (has[1] + n) % 3 else 75), ""]
    if has[2] < 75:
        body += ["| Ingredient | Amount |", "|---|---|", f"| {topic} | 500 mg |", ""]
    if has[3] < 60:
        body += ["| Feature | This one | Others |", "|---|---|---|", "| Form | Fine | Basic |", ""]
    body += ["## Directions", "", "Take two a day with food.", ""]
    site = f"https://www.{rival.lower()}.example"
    body += [f"- [Guide {n}]({site}/blog/guide-{n})" for n in range(1, 2 + has[4] % 5)]
    if has[5] < 45:
        body += ["", "Reviewed by Sample Person, RD.", "",
                 "[Study](https://pubmed.ncbi.nlm.nih.gov/)"]  # fmt: skip
    node: dict[str, Any] = {"@context": "https://schema.org", "@type": "Product",
                            "name": f"{topic} {rival}", "brand": {"name": rival},
                            "offers": {"@type": "Offer", "price": price}}  # fmt: skip
    if has[6] < 80:
        node["aggregateRating"] = {"@type": "AggregateRating", "ratingValue": 4.6}
    nodes = [node]
    if has[7] < 55:
        nodes.append({"@type": "FAQPage", "mainEntity": []})
    images = "".join(f'<img src="{site}/images/{n}.png" alt="Simulated picture {n}">'
                     for n in range(1, 5))  # fmt: skip
    video = f'<iframe src="{site}/youtube/demo"></iframe>' if has[8] < 60 else ""
    about = f"{topic.capitalize()} by {rival} with a clear label. Simulated page for the demo only."
    page = pages.build(f"{topic.capitalize()} by {rival}", about, "\n".join(body),
                       {"@context": "https://schema.org", "@graph": nodes})  # fmt: skip
    return page.replace("</body>", f"{images}{video}</body>")


@cache
def _engine(settings_url: str) -> Engine:
    return create_engine(settings_url, connect_args={"timeout": 30} if "sqlite" in settings_url
                         else {})  # fmt: skip


def _published(settings: Settings, words: str) -> dict[str, db.ContentAsset]:
    """What a person has published about the product these words name. The simulated web reacts to
    it, so the demo shows how the scores move when work goes out."""
    with Session(_engine(settings.url), expire_on_commit=False) as s:
        rows = s.execute(
            select(db.ContentAsset, db.Product.feed_json)
            .join(db.Product, db.Product.id == db.ContentAsset.product_id)
            .where(db.ContentAsset.program == "aeo", db.ContentAsset.status == "published")
            .order_by(db.ContentAsset.id)
        )
        words = words.lower()
        return {
            a.channel: a for a, item in rows
            if item["topic"].lower() in words or item["ingredients"][0]["name"].lower() in words
            or item["url"].lower() == words
        }  # fmt: skip


class DemoWeb:
    simulated = True

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def search(
        self, query: str, limit: int, include_domains: list[str] | None = None
    ) -> SearchResult:
        topic = _topic(query)
        if include_domains:  # who talks about this brand
            brand = query.split('"')[1]
            known = brand.split()[0] in RIVALS
            plan = [("forum", 3 if known else _dice(brand, topic) % 2),
                    ("video", 2 if known else 0),
                    ("reviews", 2 if known else _dice(topic, brand) % 3 == 0)]  # fmt: skip
            if not known:
                out = _published(self._settings, topic)
                more = {"forum": 2 * ("reddit" in out), "video": 2 * ("youtube" in out),
                        "reviews": "syndication" in out}  # fmt: skip
                plan = [(site, count + more[site]) for site, count in plan]
            hits = [
                Hit(url=f"https://{site}.example/{_slug(topic)}-{n}",
                    title=f"{brand} {topic} discussion {MARK}", snippet=f"About {topic}.")
                for site, count in plan for n in range(1, int(count) + 1)
            ]  # fmt: skip
            return SearchResult(hits=hits[:limit], source="simulated")
        return await DemoSerp().search(query, limit)

    async def scrape(self, url: str, attributes: bool = False) -> ScrapedPage:
        if sites.same_site(url, self._settings.domain):
            page = _published(self._settings, url).get("pdp")
            if page is None:
                raise CallError("The demo page has not been published yet.", 404)
            about = page.payload_json["meta_description"]
            html = pages.build(page.title, about, page.body_markdown, page.schema_json_ld)
            return ScrapedPage(url=url, html=html, images=[], videos=[], attributes=None)
        site, _, slug = url.removeprefix("https://www.").partition(".example/products/")
        rival = next((r for r in RIVALS if r.lower() == site), RIVALS[0])
        topic = slug.replace("-", " ")
        html = rival_page(rival, topic)
        root = f"https://www.{site}.example"
        return ScrapedPage(
            url=url,
            html=html,
            images=[f"{root}/images/{n}.png" for n in range(1, 4)],
            videos=[f"{root}/videos/how-to-use-{slug}"],
            attributes=ProductAttributes(
                product_name=f"{topic.capitalize()} by {rival} {MARK}", brand=rival,
                price=f"${18 + _dice(rival, topic) % 25}.99", ingredient_forms=[topic],
                dosage_per_serving="500 mg", dosage_transparent=_dice(rival) % 2 == 0,
                benefit_claims=[f"Made for daily {topic} users"],
                key_phrases=[f"clean {topic}", "clear label", "daily routine"],
                third_party_seals=["NSF"] if _dice(rival, topic) % 2 else [],
                faqs=[FaqItem(question=f"What does {topic} do?", answer=_filler(20))],
                objections_answered=["Taste", "Serving size"],
            ),
        )  # fmt: skip

    async def map(self, url: str, search: str, limit: int) -> list[Hit]:
        count = 3 + _dice(url, search) % 6
        return [Hit(url=f"{url}/blog/{_slug(search)}-{n}") for n in range(1, count + 1)][:limit]


class DemoSerp:
    async def search(self, query: str, limit: int) -> SearchResult:
        topic = _topic(query)
        places = [f"https://reviews.example/best-{_slug(topic)}",
                  f"https://forum.example/{_slug(topic)}",
                  *(_url(r, topic) for r in _rivals(topic))]  # fmt: skip
        hits = [
            Hit(url=u, title=f"{topic.capitalize()} {MARK}", position=n,
                snippet=f"Simulated result about {topic}. From ${18 + n}.99.")
            for n, u in enumerate(places, 1)
        ]  # fmt: skip
        return SearchResult(
            hits=hits[:limit],
            questions=[f"What is the best time to take {topic}?", f"Can I take {topic} every day?",
                       f"How do I compare {topic} products?"],
            related=[f"{topic} benefits", f"{topic} dosage"],
            source="simulated",
        )  # fmt: skip

    async def shopping(self, query: str, limit: int) -> list[Competitor]:
        topic = _topic(query)
        return [
            Competitor(name=r, url=_url(r, topic), title=f"{topic.capitalize()} by {r} {MARK}",
                       price=f"${18 + _dice(r, topic) % 25}.99", source="simulated")
            for r in _rivals(topic)
        ][:limit]  # fmt: skip


class DemoEngine:
    def __init__(self, name: str, settings: Settings) -> None:
        self.name, self._settings = f"{name} {MARK}", settings

    async def ask(self, prompt: str) -> Answer:
        dice = _dice(self.name, prompt)
        rival = RIVALS[dice % len(RIVALS)]
        text = f"Simulated answer. Shoppers often compare {rival} for this."
        urls = [f"https://www.{rival.lower()}.example/", "https://forum.example/best-supplements",
                "https://journal.example/overview"]  # fmt: skip
        if dice % 3 == 0:
            urls.append("https://reviews.example/tested")
        reach = 13 * len(_published(self._settings, prompt))
        if dice % 7 == 0 or dice % 100 < reach:
            text += f" {self._settings.brand} is another option with a clear label."
            urls.append(f"https://www.{self._settings.domain}/")
        return Answer(engine=self.name, text=text, urls=urls)


# --- the writer -------------------------------------------------------------------------


def _block(lead: list[str], more: list[str]) -> str:
    """One paragraph of 40 to 60 words."""
    out = list(lead)
    for sentence in more:
        count = len(" ".join(out).split())
        if count >= 40:
            break
        if count + len(sentence.split()) <= 60:
            out.append(sentence)
    return " ".join(out)


class _Facts:
    def __init__(self, user: dict[str, Any]) -> None:
        p = user["product_facts"]
        self.name, self.what, self.brand = p["product"], p["common_name"], p["brand"]
        self.goal = p["shopper_goal"].lower() or "a daily routine"
        self.parts = [f"{i['amount']} of {i['name']}" for i in p["ingredients_per_serving"]]
        self.first = p["ingredients_per_serving"][0]
        self.use = p["directions"]
        self.seals = p["certifications"] if isinstance(p["certifications"], list) else []
        self.evidence = user.get("evidence", [])

    @property
    def contains(self) -> str:
        return " and ".join([", ".join(self.parts[:-1]), self.parts[-1]] if self.parts[1:]
                            else self.parts)  # fmt: skip

    def quoted(self, n: int = 0) -> str:
        if not self.evidence:
            return "We found no study we could quote for this, so we make no claim about it."
        e = self.evidence[n % len(self.evidence)]
        return f'One source puts it this way: "{e["quote"].rstrip(".")}" [{e["id"]}].'

    def tested(self) -> str:
        if self.seals:
            return f"This product carries the {' and '.join(self.seals)} mark."
        return "Look for a seal from an outside lab, and ask the seller for the report."

    def answer(self, question: str, n: int = 0) -> str:
        q = question.lower()
        pool = [
            "Check the label each time you buy, because amounts can change.",
            "Ask a pharmacist or doctor first if you take medicine, are pregnant or have a health "
            "condition.",
            "Keep the package, so you can look up the amounts and the warnings later.",
            "Food matters too, and a supplement only adds to what you already eat.",
        ]
        if "do in the body" in q or q.startswith("what does") or q.startswith("what is a"):
            return _block([self.quoted(n)], [
                f"Each serving of {self.name} has {self.contains}.", *pool])  # fmt: skip
        if "how much" in q:
            return _block([f"Each serving has {self.contains}. {self.use}"], pool)
        if "time" in q or "when" in q:
            return _block([f"Follow the label first. It says: {self.use}",
                           "Tie it to something you already do each day, so it is easy to "
                           "remember."], pool)  # fmt: skip
        if "every day" in q:
            return _block([f"The label is written for daily use. It says: {self.use}",
                           "Don't take more than that."], pool[1:] + pool[:1])  # fmt: skip
        if "compare" in q:
            return _block(
                [
                    "Compare the amount per serving, the form of the ingredient, the "
                    "number of servings and who tested it.",
                    self.tested(),
                ],
                pool,
            )
        return _block(
            [
                f"Choose one that lists every amount, suits {self.goal} and fits your "
                f"day. {self.name} has {self.contains} per serving.",
                self.tested(),
            ],
            pool,
        )

    def compare(self) -> str:
        return (
            f"| What to compare | {self.name} | Why it matters |\n|---|---|---|\n"
            f"| Amount per serving | {self.contains} | Shows what you really get |\n"
            f"| Outside testing | {', '.join(self.seals) or 'None listed yet'} | "
            "Checks the label against the contents |\n"
            f"| Directions | {self.use} | Tells you how it fits your day |"
        )


def _title(text: str) -> str:
    return text[:1].upper() + text[1:]


def _content(user: dict[str, Any], first: bool) -> dict[str, Any]:
    f, channel = _Facts(user), user["channel"]
    questions = user["shopper_questions"]
    name = _title(f.what)
    about = f"{name} with every amount on the label, clear directions and sources you can check."
    blocks = "\n\n".join(f"## {q}\n\n{f.answer(q, n)}" for n, q in enumerate(questions))
    intro = (f"{f.name} is a supplement with {f.contains} per serving. It suits people who want "
             f"{f.what} for {f.goal} and like to see every amount.")  # fmt: skip
    if channel == "pdp":
        title = f"{name} for {f.goal}, every amount listed"
        if len(title) > 65:
            title = f"{name}, every amount listed"
        return {
            "title": title,
            "meta_description": about,
            "body_markdown": f"{intro}\n\n{blocks}\n\n## How it compares\n\n{f.compare()}",
        }
    if channel == "blog":
        cited = "\n\n".join(f"- {f.quoted(n)}" for n in range(len(f.evidence)))
        return {"title": f"How to choose {f.what}: a plain guide", "meta_description": about,
                "body_markdown": f"Choose by the amount, the form and the testing, in that order. "
                f"The rest is detail.\n\n{blocks}\n\n## What the evidence says\n\n"
                f"{cited or f.quoted()}\n\n## What to compare\n\n{f.compare()}"}  # fmt: skip
    if channel == "reddit":
        slip = "I've been taking it and it is guaranteed to work. Buy now! " if first else ""
        return {
            "title": f"What the label on {f.what} does and doesn't tell you",
            "body_markdown": f"## Post\n\n{slip}People ask us how to read these labels, so "
            f"here is the short version.\n\n{f.quoted()} That is one source, and it doesn't "
            "settle every question.\n\nWhat we would check: the amount per serving, the form, "
            "and whether an outside lab report is public.\n\nWhat do you look for first when "
            f"you compare labels?\n\n## Reply\n\n{f.answer('How do I compare them?')}",
        }
    if channel == "facebook":
        hook = "Clinically proven and guaranteed." if first else "Read the back of the pack first."
        return {"title": f"Reading a {f.what} label", "body_markdown":
                f"## Feed post\n\n{hook} It shows the amount per serving, the form and the "
                f"directions. Ours lists {f.contains}. Which line do you read first?\n\n"
                "## Myth-busting carousel\n\n1. Myth: a longer list is better. Fact: the amounts "
                "matter more.\n2. Myth: all forms are the same. Fact: forms can be absorbed "
                "differently.\n3. Myth: more is better. Fact: stay with the label.\n"
                "4. Myth: a nice "
                "label means testing. Fact: look for an outside seal.\n5. Myth: supplements "
                "replace meals. Fact: they only add to them.\n\n## Ad hooks\n\n- Every amount, "
                "in plain sight.\n- A label you can read in one breath.\n- Ask what is in it. "
                "Then ask how much."}  # fmt: skip
    if channel == "youtube":
        return {"title": f"{name}: how to read the label", "meta_description": about,
                "body_markdown": "## Hook (0:00-0:03)\n\nTurn the pack around. The answer is on "
                f"the back.\n\n## Script\n\n0:03 {f.answer('How much is in it?')}\n\nB-roll: our "
                f"pack turning, then a close view of the amounts.\n\n1:00 {f.quoted()}\n\nB-roll: "
                "the ingredient poured into a glass bowl on a plain table.\n\n2:00 "
                f"{f.answer('How do I compare them?')}\n\nB-roll: two unbranded packs side by "
                "side.\n\n## Description\n\nHow to read a supplement label, step by step.\n\n"
                "0:00 The back of the pack\n0:03 Amounts\n1:00 What a source says\n2:00 How to "
                "compare\n\n## Pinned comment\n\nWhich part of a label is hardest to read? Tell us "
                "and we will cover it.\n\n## Short version\n\nTurn the pack around. Find the "
                "amount. Find the form. Find the seal. That is the whole test."}  # fmt: skip
    return {"title": f"What a good {f.what} label looks like", "meta_description": about,
            "body_markdown": "## LinkedIn\n\nTrust in supplements starts with the label. We list "
            f"every amount and say what is not known yet. {f.quoted()}\n\n## Medium\n\nA label is "
            f"a promise that can be checked. {f.quoted(1)}\n\n{f.answer('How do I compare?')}\n\n"
            "## Substack\n\nHello. This week we turned the pack around and read it aloud. "
            f"{f.answer('How much is in it?')}\n\n## Quora\n\n"
            f"{f.answer(questions[-1] if questions else 'Which one?')}"}  # fmt: skip


def _feed(user: dict[str, Any], _: bool) -> dict[str, Any]:
    f = _Facts(user)
    asked = [f"What does {f.first['name']} do in the body?",
             f"How much is in one serving of {f.what}?",
             f"How do I compare {f.what} products?"]  # fmt: skip
    return {
        "title": f"{f.brand} {f.name}",
        "description": f"{f.name} has {f.contains} per serving. Every amount is on the label, so "
        f"you can compare it with others. It suits adults who want {f.what} for {f.goal}. "
        "It is a dietary supplement and adds to a normal diet. Check the warnings before you buy, "
        "and ask a pharmacist if you take medicine.",
        "highlights": [f"{f.contains} per serving", _title(f.use), "Every amount on the label",
                       *([f"{' and '.join(f.seals)} mark"] if f.seals else [])],
        "questions": [{"question": q, "answer": f.answer(q, n)} for n, q in enumerate(asked)],
    }  # fmt: skip


def _strategy(user: dict[str, Any], _: bool) -> dict[str, Any]:
    f = _Facts(user)
    split = {1: [100], 2: [60, 40], 3: [50, 30, 20]}.get(len(user["budget_parts"]), [])
    return {
        "goal": user["requested_goal"] or "Reach shoppers who compare labels",
        "budget_allocation": [{"name": n, "percent": p}
                              for n, p in zip(user["budget_parts"], split, strict=False)],
        "target_audience_or_hints": [
            f"Adults who compare {f.what} labels before they buy",
            f"People reading about {f.goal} and daily habits",
            "Shoppers who ask who tested a product",
        ],
        "key_differentiator": f"The label shows {f.contains} per serving, with nothing hidden.",
    }  # fmt: skip


def _chat(user: dict[str, Any], first: bool) -> dict[str, Any]:
    f = _Facts(user)
    title = "The clearest and most complete supplement label you will read" if first else (
        "Every amount, in view")  # fmt: skip
    return {
        "context_hints": [
            f"Comparing forms and amounts of {f.what} before buying",
            f"Asking how to read a {f.what} label and what the amounts mean",
            f"Planning a daily routine around {f.goal}",
            "Looking for supplements that an outside lab has checked",
        ],
        "ads": [
            {"title": title, "body": "See each ingredient before you choose."},
            {"title": "Read the label first", "body": "Amounts, form and directions in one place."},
            {"title": "Simple daily habit", "body": "Clear directions that fit a normal day."},
        ],
    }


def _meta(user: dict[str, Any], first: bool) -> dict[str, Any]:
    f = _Facts(user)
    hook = "Are you tired of confusing labels?" if first else "Turn the pack around."
    return {
        "ads": [
            {"hook": hook, "primary_text": f"Ours says {f.contains} per serving. That is all "
             "of it, in plain words.", "headline": "Every amount, in plain sight",
             "description": "Read it before you buy"},
            {"hook": "Two minutes with a label can save a bad buy.", "primary_text": "Check the "
             "amount, the form and who tested it. Then compare.", "headline": "Compare the label",
             "description": "Amount, form, testing"},
            {"hook": "Small habits are easier to keep.", "primary_text": f"{f.use} It is on the "
             "pack, so you never have to guess.", "headline": "A simple daily step",
             "description": "Clear directions"},
        ],
        "call_to_action": "LEARN_MORE",
        "interests_to_look_up": ["Nutrition", "Healthy cooking", _title(f.goal)],
    }  # fmt: skip


def _google(user: dict[str, Any], first: bool) -> dict[str, Any]:
    f = _Facts(user)
    short = _title(f.what)
    amount = f"{f.first['amount']} per Serving"
    heads = [
        short, amount, "Every Amount Listed", "Read the Label First", "Clear Daily Directions",
        "Compare Before You Buy", "Plain Label, Plain Facts", "Simple Daily Supplement",
        "See What Is Inside", "Know Your Serving Size", "Facts Before Flavor Text",
        "Made for Label Readers", "Check the Form and Amount", "Straightforward Supplements",
        "Ask Us What Is in It",
    ]  # fmt: skip
    if first:
        heads[2] = "Every Single Amount Listed on the Label"
    return {
        "headlines": heads,
        "descriptions": [
            "See each ingredient and its amount before you buy. Clear directions on every pack.",
            "Compare the form, the amount and the number of servings in one place.",
            "A supplement label should be easy to read. Ours lists what is inside.",
            "Look up the ingredients, the directions and the warnings on the product page.",
        ],
        "long_headlines": ["See every ingredient and amount before you choose",
                           f"{short} with a label you can read in one breath"],
        "keywords": [f.what, f"{f.what} supplement", f"buy {f.what}", f"{f.what} label",
                     f"{f.what} per serving", f"compare {f.what}"],
        "negative_keywords": ["recipe", "wholesale"],
        "callouts": ["Every amount listed", "Clear directions", "Warnings up front",
                     "Ships in the US"],
    }  # fmt: skip


_WRITERS = {"Content": _content, "FeedText": _feed, "Strategy": _strategy, "ChatAds": _chat,
            "MetaAds": _meta, "GoogleAds": _google}  # fmt: skip


class DemoWriter:
    name = f"writer {MARK}"

    async def write(self, system: str, user: str, shape: type[T], temperature: float) -> T:
        data, _ = json.JSONDecoder().raw_decode(user)
        return shape.model_validate(_WRITERS[shape.__name__](data, "Previous draft:" not in user))


class DemoJudge:
    """Scores by a few simple signs. It shows how the loop works, not how good the text is."""

    name = f"judge {MARK}"

    async def write(self, system: str, user: str, shape: type[T], temperature: float) -> T:
        data = json.loads(user)
        text = json.dumps(data["draft"]).lower()
        pushy = [w for w in ("buy now", "guaranteed", "clinically proven", "are you tired")
                 if w in text]  # fmt: skip
        cited = "[e1]" in text or "background_evidence" in data["context"]
        parts = {
            "seo_aeo_geo_score": 9.0 if cited else 8.2,
            "conversion_score": 6.0 if pushy else 8.6,
            "channel_authenticity_score": 4.0 if pushy else 8.8,
        }
        flagged = []
        if data["channel"] == "blog" and "stress" in text:  # a case for a person to settle
            flagged = ['"stress and calm" could be read as a claim about anxiety']
        critique = f"Remove: {', '.join(pushy)}." if pushy else "Simulated verdict. Reads clearly."
        return shape.model_validate({**parts, "compliance_flags": flagged, "critique": critique})


def services(settings: Settings) -> Services:
    names = ("ChatGPT search", "Perplexity", "Gemini")
    return Services(
        web=DemoWeb(settings), serp=DemoSerp(), writer=DemoWriter(), judge=DemoJudge(),
        engines=[DemoEngine(n, settings) for n in names],
    )  # fmt: skip
