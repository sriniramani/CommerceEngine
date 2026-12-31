"""What may be said about a supplement. Used on label text, model answers and spoken replies.

A supplement label may say how a nutrient supports the body. It may not say the product treats,
cures, prevents or diagnoses a disease (21 CFR 101.93). A maker's label can break that rule, so
label text goes through the same filter as our own words.
"""

from __future__ import annotations

import re

DISEASE = (
    r"diabet\w*|cancer\w*|tumou?rs?|alzheimer\w*|dementia|parkinson\w*|arthrit\w*|osteoarthrit\w*|"
    r"osteoporosis|hypertension|high blood pressure|heart (?:disease|attack|failure)|strokes?|"
    r"depression|anxiety(?: disorder)?|adhd|autism|insomnia|covid\S*|influenza|\bflu\b|"
    r"(?:common )?colds?\b|infections?|\butis?\b|asthma|allerg(?:y|ies)|eczema|psoriasis|"
    r"migraines?|epilepsy|seizures?|hiv|aids|hepatitis|cirrhosis|(?:kidney|liver) disease|"
    r"crohn\S*|colitis|\bibs\b|irritable bowel|gout|lupus|fibromyalgia|thyroid disease|an[ae]?emia|"
    r"obesity|high cholesterol|diseases?|illness(?:es)?|"
    r"viruses|viral|bacterial|inflammation"
)
_VERBS = (
    r"treats?|treating|treatment (?:for|of)|cures?|curing|prevents?|preventing|prevention of|"
    r"diagnos\w+|mitigat\w+|heals?|healing|reverses?|reversing|eliminat\w+|fights?|combats?|"
    r"relieves?|alleviat\w+|remed(?:y|ies)|protects? (?:you )?(?:from|against)|kills?"
)
# Never allowed in our own words, with or without a disease.
BANNED = re.compile(
    r"\b(?:cures?|cured|curing|treats?|treated|treating|heals?|diagnoses?|prevents?|preventing|"
    r"mitigates?|clinically[- ]proven|doctor[- ]recommended|fda[- ](?:approved|certified|cleared)|"
    r"guarantee[sd]?|miracle|risk[- ]free|no side effects?|completely safe|100% safe|"
    r"replaces? (?:your|a) (?:medicine|medication|prescription))\b",
    re.I,
)
DISEASE_CLAIM = re.compile(
    rf"\b(?:{_VERBS}|reduces?|lowers?|helps? with|good for|works? for)\b[^.?!]{{0,60}}?"
    rf"\b(?:{DISEASE})",
    re.I,
)
# The statement the law asks for names a disease on purpose.
NOTICE = re.compile(r"[^.?!\n]*\bnot intended to (?:diagnose|treat)[^.?!\n]*[.?!]?", re.I)
_STRUCTURE = re.compile(
    r"\b(?:supports?|helps? (?:support|maintain|promote)|promotes?|maintains?|contributes? to|"
    r"essential for|important for)\b",
    re.I,
)
_NOT_A_CLAIM = re.compile(
    r"not been evaluated|not intended to|keep out|consult|questions|www\.|\.com|recycl|"
    r"suggested use|\btake \w+|capsules? per|every \d+ hours|satisf|money|#1|best|"
    r"proven|studies|clinical|mission|farmer|planet|donat",
    re.I,
)


def problems(text: str) -> list[str]:
    """Phrases that turn a sentence into a drug or guarantee claim."""
    found = [m.group().strip() for m in BANNED.finditer(text)]
    return found + [m.group().strip() for m in DISEASE_CLAIM.finditer(text)]


def allowed_claims(statements: list[str], limit: int = 4) -> list[str]:
    """Short structure/function sentences from a label that pass the filter, word for word."""
    kept: dict[str, None] = {}
    for statement in statements:
        for sentence in re.split(
            r"(?<=[.!?])\s+|\s*[†*•|]+\s*|\s+(?=Free of\b)|"
            r"(?<=[a-z])(?=(?:Helps?|Supports?|Promotes?) )",
            statement,
        ):
            s = sentence.strip(" .†*•-")
            if not 12 <= len(s) <= 140 or not _STRUCTURE.search(s) or _NOT_A_CLAIM.search(s):
                continue
            if re.search(r"[a-z]{3}[A-Z][a-z]{2}|family owned", s):
                continue  # lines the database ran together
            if not problems(s) and not re.search(rf"\b(?:{DISEASE})", s, re.I):
                kept.setdefault(s)
    return list(kept)[:limit]
