"""Fixed rules for every draft. They run before the judge, after it and after a person's edit.

They catch what must never go out: disease and guarantee claims, amounts and figures that no source
supports, seals the product doesn't hold, invented experience and links the writer made up. They
are a filter, not legal advice.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

from shared.schemas import Evidence, FeedItem
from src.supplements import claims

FDA = (  # 21 CFR 101.93(c)
    "These statements have not been evaluated by the Food and Drug Administration. This product "
    "is not intended to diagnose, treat, cure, or prevent any disease."
)
_DISEASE = re.compile(rf"\b(?:{claims.DISEASE})", re.I)
_SEALS = {
    "NSF": r"\bNSF\b",
    "USP": r"\bUSP\b",
    "Informed Choice": r"\binformed[- ]choice\b",
    "Informed Sport": r"\binformed[- ]sport\b",
    "Non-GMO": r"\bnon[- ]?gmo\b",
    "Organic": r"\b(?:usda |certified )organic\b",
    "Vegan": r"\bvegan\b",
}
_OURS = (
    r"\b(?:we|our|ours|us|this (?:product|formula|supplement|powder|capsule)|"
    r"it (?:is|has|carries))\b"
)
_TESTED = re.compile(r"\b(?:third[- ]party|independently|lab)[- ]test(?:ed|ing)\b", re.I)
_FIGURE = re.compile(
    r"(?<![\w.:])(\d[\d,]*(?:\.\d+)?)\s?-?\s?(mg|mcg|µg|kg|g|iu|billion|cfu|%|percent|participants|"
    r"adults|people|trials|studies|servings?|capsules?|softgels?|tablets?|scoops?|weeks?|days)\b"
    r"|(?<![\w.])(\d[\d,]*(?:\.\d+)?)\s?%",
    re.I,
)
_PRICE = re.compile(r"\$\s?(\d[\d,]*(?:\.\d{1,2})?)")
_HYPE = re.compile(
    r"#\s?1\b|\bnumber one\b|\bbest[- ]selling\b|\b(?:doctors?|experts?|dietitians?) "
    r"(?:recommend|trust|love)|\bscientifically proven\b|\bproven to\b|\binstant(?:ly)? results?\b|"
    r"\bthe best (?:supplement|product|choice|brand|quality)\b|\bthe best[!.]|"
    r"\bmedical[- ]grade\b|\bpharmaceutical[- ]grade\b|\bfda\b",
    re.I,
)
_EXPERIENCE = re.compile(  # but not a shopper's question, such as "Can I take it every day?"
    r"\bI(?:'ve| have) (?:been )?(?:taken|taking|tried|used|using|felt|lost|gained|slept|noticed|"
    r"switched)\b|\bI (?:took|tried|used|felt|feel|lost|gained|slept|noticed|switched)\b|"
    r"(?<!can )(?<!should )(?<!could )(?<!may )(?<!do )(?<!if )(?<!when )\bI (?:take|use)\b|"
    r"\bworked for me\b|\bchanged my life\b|\bmy (?:doctor|sleep|results)\b|"
    r"\b(?:our|my) customers? (?:say|love|report|tell)",
    re.I,
)
_REVIEWER = re.compile(r"\b(?:reviewed|approved|written) by\b|\bDr\.? [A-Z]")
_PROMISE = re.compile(  # nobody can promise this about a supplement
    r"\b(?:ensur|guarante|assur)\w*\s+(?:[\w']+,?\s+){0,3}(?:safety|efficacy|effectiveness)"
    r"\b|\bsafe(?:ty)? and (?:effective|efficacy)\b",
    re.I,
)
# Only allowed if the feed or a quoted source says something about it.
_SUPPORTED = (
    (re.compile(r"\b(?:highly|more|better|superior|optimal|enhanced|maximum|improved)\s+(?:\w+\s+)?"
                r"(?:bioavailab|absor)\w+", re.I),
     re.compile(r"bioavailab|absor", re.I)),
    (re.compile(r"\b(?:gentle|eas(?:y|ier)|kind(?:er)?) (?:on|for) (?:the |your )?(?:stomach|"
                r"digestion)\b|\beas(?:y|ier) to digest\b|\bstomach[- ]friendly\b|"
                r"\bgentle digest\w+|\beasier digestion\b", re.I),
     re.compile(r"gentle|stomach|tolerated|digest", re.I)),
)  # fmt: skip
_STAND_IN = re.compile(r"\b(?i:competitor|brand|product|option) [A-D]\b")
_OTHERS = re.compile(
    r"\b(?:competitors?|(?:other|typical|average|most|leading|generic|standard) (?:\w+ )?"
    r"(?:brands?|products?|powders?|capsules|supplements?))\b",
    re.I,
)
_LINK = re.compile(r"https?://|www\.|\]\(")
_ABOUT_YOU = re.compile(  # Meta: an ad may not suggest it knows a person's health or body
    r"\b(?:do you (?:have|suffer|struggle)|are you (?:tired|overweight|anxious|stressed|deficient|"
    r"struggling|suffering)|(?:struggling|suffering) (?:with|from)|"
    r"your (?:weight|fat|belly|condition|diagnosis|deficiency|pain|low \w+))\b",
    re.I,
)


def strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from strings(v)


def _number(text: str) -> str:
    value = text.replace(",", "")
    return value.rstrip("0").rstrip(".") if "." in value else value


def known_figures(item: FeedItem, evidence: list[Evidence]) -> set[str]:
    """Every number the feed or a quoted source states."""
    source = [item.name, item.dosage, item.topic, *item.warnings, *(e.quote for e in evidence)]
    source += [i.amount for i in item.ingredients] + [i.name for i in item.ingredients]
    source += [e.title for e in evidence]
    return {_number(n) for t in source for n in re.findall(r"\d[\d,]*(?:\.\d+)?", t)}


def _said(item: FeedItem, evidence: list[Evidence]) -> str:
    feed = item.model_dump(exclude={"url", "image_url", "video_url"})
    return " ".join([*strings(feed), *(f"{e.quote} {e.title}" for e in evidence)])


def flags(
    draft: dict[str, Any], item: FeedItem, evidence: list[Evidence], social_ad: bool = False
) -> list[str]:
    """Reasons this draft may not go out. Each one names the words that caused it."""
    out: dict[str, None] = {}
    figures = known_figures(item, evidence)
    said = _said(item, evidence)
    held = " ".join(item.certifications).lower()
    ours = re.compile(f"{_OURS}|{re.escape(item.name)}", re.I)
    for text in strings(draft):
        for phrase in claims.problems(text):
            out[f'Drug or guarantee claim: "{phrase}"'] = None
        for m in _DISEASE.finditer(text):
            if m.group() == "aids":  # "it aids digestion"
                continue
            out[f'Names a disease: "{m.group()}"'] = None
        for pattern, why in (
            (_HYPE, "Unsupported superlative or authority"),
            (_PROMISE, "Promises safety or effect"),
            (_STAND_IN, "Compares with an invented product"),
            (_EXPERIENCE, "Personal experience nobody had"),
            (_REVIEWER, "Names a reviewer who is not on record"),
        ):
            for m in pattern.finditer(text):
                out[f'{why}: "{m.group()}"'] = None
        for pattern, needed in _SUPPORTED:
            if not needed.search(said):
                for m in pattern.finditer(text):
                    out[f'No source says this: "{m.group()}"'] = None
        for line in text.splitlines():
            if line.lstrip().startswith("|") and (other := _OTHERS.search(line)):
                out[f'The table compares with "{other.group()}", without a source'] = None
        if _LINK.search(text):
            out["Contains a link. Links are added by code, from checked sources."] = None
        for m in _FIGURE.finditer(text):
            if _number(m[1] or m[3]) not in figures:
                out[f'Figure without a source: "{m.group().strip()}"'] = None
        for m in _PRICE.finditer(text):
            if abs(float(m[1].replace(",", "")) - item.price) > 0.001:
                out[f'Price is not the one in the feed: "{m.group()}"'] = None
        for ref in re.findall(r"\[(E\d+)\]", text):
            if ref not in {e.id for e in evidence}:
                out[f"Cites {ref}, which is not in the evidence."] = None
        for sentence in re.split(r"(?<=[.!?])\s+|\n", text):
            if not ours.search(sentence):
                continue  # general advice, such as "look for a USP seal"
            for seal, pattern in _SEALS.items():
                if re.search(pattern, sentence, re.I) and seal.lower() not in held:
                    out[f"Claims a seal the feed doesn't list: {seal}"] = None
            if _TESTED.search(sentence) and not held:
                out["Claims outside testing, but the feed lists no certification."] = None
        if social_ad:
            for m in _ABOUT_YOU.finditer(text):
                out[f'Suggests something about the reader\'s health or body: "{m.group()}"'] = None
    return list(out)
