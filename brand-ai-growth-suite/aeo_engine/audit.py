"""Module 3: scores for our page and the leader's, by the same fixed checks.

Code counts what is on the page, so the same page always gets the same score. ``lift`` is the part
of our own 0 to 100 score that a fix can win back. It is not a promise about Google's order.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from shared.schemas import Gap, OffPage, PageFacts, Pillar, Priority, Scores

WEIGHTS: dict[Pillar, float] = {"seo": 0.35, "aeo": 0.35, "geo": 0.30}
_STOP = set("a an and are be best can do does for from how i in is it my of on or should the to "
            "what when which who why with you your much many there".split())  # fmt: skip
_AMOUNT = re.compile(r"\b\d[\d,.]*\s?(?:mg|mcg|µg|g|iu|billion|cfu)\b", re.I)
_USE = re.compile(r"\b(?:suggested use|directions|how to (?:take|use)|serving size|take (?:one|two|"
                  r"three|\d)|mix (?:one|\d))\b", re.I)  # fmt: skip
_STAT = re.compile(r"\b\d[\d,.]*\s?(?:%|percent|trials|studies|participants|adults|people)", re.I)


@dataclass
class Seen:
    """One side of the comparison."""

    facts: PageFacts
    off: OffPage
    keywords: list[str]
    questions: list[str]


@dataclass(frozen=True)
class Check:
    id: str
    pillar: Pillar
    points: int  # out of 100 in its pillar
    label: str
    channel: str
    fix: str
    score: Callable[[Seen], float]
    needs_person: bool = False


def terms(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words} - _STOP


def _share(count: float, enough: float) -> float:
    return min(count / enough, 1.0)


def _keywords(s: Seen) -> float:
    if not s.keywords:
        return 0.0
    on_page = terms(f"{s.facts.title} {s.facts.text}")
    covered = sum(terms(k) <= on_page for k in s.keywords) / len(s.keywords)
    return covered / 2 + (terms(s.keywords[0]) <= terms(s.facts.title)) / 2


def _metadata(s: Seen) -> float:
    title = 20 <= len(s.facts.title) <= 65
    return title / 2 + (70 <= len(s.facts.description) <= 165) / 2


def _media(s: Seen) -> float:
    f = s.facts
    alt = f.images_with_alt / f.images if f.images else 0
    return _share(f.images, 3) * 0.4 + alt * 0.3 + bool(f.videos) * 0.3


def _dosage(s: Seen) -> float:
    listed = len(_AMOUNT.findall(s.facts.text)) >= 1
    table = any({"ingredient", "amount"} <= terms(t) for t in s.facts.tables)
    return listed * 0.3 + table * 0.4 + bool(_USE.search(s.facts.text)) * 0.3


def _comparison(s: Seen) -> float:
    plain = [t for t in s.facts.tables if not {"ingredient", "amount"} <= terms(t)]
    return float(bool(plain))


def _asked(s: Seen) -> float:
    if not s.questions:
        return 0.0
    answered = [terms(q.question) for q in s.facts.questions]

    def covered(question: str) -> bool:
        want = terms(question)
        return any(want and len(want & a) / len(want) >= 0.6 for a in answered)

    return sum(map(covered, s.questions)) / len(s.questions)


def _answer_first(s: Seen) -> float:
    return _share(sum(40 <= q.words <= 60 for q in s.facts.questions), 4)


def _voice(s: Seen) -> float:
    spoken = re.compile(r"(?:what|how|who|when|why|which|can|is|are|does|do|should)\b", re.I)
    ok = [q for q in s.facts.questions if spoken.match(q.question) and 0 < q.words <= 60]
    return _share(len(ok), 3)


def _entity(s: Seen) -> float:
    if not s.facts.h1 or not s.facts.schema_name:
        return 0.0
    name = terms(s.facts.schema_name)
    fits = [bool(name & terms(x)) and len(name & terms(x)) / len(name) >= 0.5
            for x in (s.facts.h1[0], s.facts.title)]  # fmt: skip
    return (sum(fits) + bool(s.facts.schema_brand)) / 3


def _schema(*types: str) -> Callable[[Seen], float]:
    return lambda s: float(any(t in s.facts.schema_types for t in types))


CHECKS: tuple[Check, ...] = (
    Check("keywords", "seo", 20, "Shopper phrases in the title and text", "pdp",
          "Put the main phrase in the title and answer the other phrases in the text.", _keywords),
    Check("headings", "seo", 10, "One H1 and clear H2 sections", "pdp",
          "Use one H1 and at least three H2 sections.",
          lambda s: (len(s.facts.h1) == 1) / 2 + _share(len(s.facts.h2), 3) / 2),
    Check("metadata", "seo", 10, "Title and description at a readable length", "pdp",
          "Write a title of 20 to 65 characters and a description of 70 to 165.", _metadata),
    Check("product_schema", "seo", 10, "Product JSON-LD", "pdp",
          "Add Product JSON-LD with price, brand and amounts from the inventory.",
          _schema("Product")),
    Check("faq_schema", "seo", 8, "FAQPage JSON-LD", "pdp",
          "Mark up the questions on the page as FAQPage.", _schema("FAQPage")),
    Check("review_schema", "seo", 7, "Review or rating JSON-LD", "pdp",
          "Collect real customer reviews and add their rating to the feed. "
          "Ratings are never made up.", _schema("Review", "AggregateRating"), True),
    Check("internal_links", "seo", 8, "Links to related pages", "pdp",
          "Link to at least three related products.",
          lambda s: _share(s.facts.internal_links, 3)),
    Check("media", "seo", 12, "Images with alt text, and a video", "youtube",
          "Film the script, then add the video and three described photos to the page.", _media),
    Check("reviewer", "seo", 7, "Named expert reviewer (MD, RD, PhD)", "pdp",
          "Ask a licensed reviewer to check the page, then add their name and licence.",
          lambda s: float(s.facts.reviewer), True),
    Check("citations", "seo", 8, "Links to PubMed or NIH", "blog",
          "Cite at least two studies or NIH pages.",
          lambda s: _share(len(s.facts.citations), 2)),
    Check("answer_first", "aeo", 30, "Answers of 40 to 60 words under question headings", "pdp",
          "Answer at least four shopper questions, each in 40 to 60 words.", _answer_first),
    Check("comparison", "aeo", 20, "Comparison table", "pdp",
          "Add a table that shows what to compare when choosing.", _comparison),
    Check("dosage", "aeo", 20, "Ingredient table, amounts and how to use", "pdp",
          "Show each ingredient with its amount per serving, and the directions.", _dosage),
    Check("people_ask", "aeo", 20, "Questions people also ask", "blog",
          "Cover the questions Google and shoppers ask.", _asked),
    Check("voice", "aeo", 10, "Spoken-style questions with short answers", "blog",
          "Phrase headings as people say them and keep answers under 60 words.", _voice),
    Check("forum_mentions", "geo", 20, "Named in forum threads", "reddit",
          "Take part in threads as the brand, openly, with useful facts.",
          lambda s: _share(s.off.forum, 3)),
    Check("video_mentions", "geo", 15, "Named in videos", "youtube",
          "Publish an explainer and offer samples to reviewers, with disclosure.",
          lambda s: _share(s.off.video, 3)),
    Check("review_mentions", "geo", 15, "Named on review sites", "syndication",
          "Offer test results and expert comment to review sites and publications.",
          lambda s: _share(s.off.review, 3)),
    Check("ai_share", "geo", 25, "Share of AI answers that name the brand", "syndication",
          "Publish facts that answer engines can quote, on pages they already cite.",
          lambda s: s.off.ai_share),
    Check("citable_stats", "geo", 10, "Figures that can be quoted", "blog",
          "State study sizes and results, each with its source.",
          lambda s: _share(len(_STAT.findall(s.facts.text)), 3)),
    Check("entity", "geo", 8, "Same product and brand name everywhere", "pdp",
          "Use one product name in the title, H1 and JSON-LD.", _entity),
    Check("category_terms", "geo", 7, "Brand named beside the category", "facebook",
          "Use the product's common name whenever the brand is named.",
          lambda s: _share(s.off.with_category, 3)),
)  # fmt: skip


def measure(seen: Seen) -> dict[str, float]:
    return {c.id: round(c.score(seen), 3) for c in CHECKS}


def score(measured: dict[str, float]) -> Scores:
    pillar = {p: sum(c.points * measured[c.id] for c in CHECKS if c.pillar == p) for p in WEIGHTS}
    overall = sum(WEIGHTS[p] * v for p, v in pillar.items())
    return Scores(overall=round(overall, 1), **{p: round(v, 1) for p, v in pillar.items()})


def _priority(points: float) -> Priority:
    return "high" if points >= 4 else "medium" if points >= 2 else "low"


def gaps(ours: dict[str, float], leader: dict[str, float] | None) -> list[Gap]:
    """Every check we don't fully meet. Those where the leader is ahead come first."""
    out = []
    for c in CHECKS:
        worth = WEIGHTS[c.pillar] * c.points
        theirs = leader[c.id] if leader else None
        lift = round(worth * (1 - ours[c.id]), 2)
        if lift <= 0:
            continue
        behind = round(max(0.0, worth * ((theirs or 0) - ours[c.id])), 2)
        out.append(
            Gap(check=c.id, pillar=c.pillar, label=c.label, ours=ours[c.id], leader=theirs,
                behind=behind, lift=lift, priority=_priority(lift), fix=c.fix, channel=c.channel,
                needs_person=c.needs_person)
        )  # fmt: skip
    return sorted(out, key=lambda g: (g.behind == 0, -g.lift, g.check))
