"""Reads safety details out of a message: allergies, current medicines, flying and plan."""

from __future__ import annotations

import re

from pydantic import BaseModel, Field

from src.safety.registry import Registry
from src.safety.schemas import MemberProfile, PlanName

_END = (
    r"(?=[.;!?\n]|,? (?:and|but|so) (?:i|i'm|i've|my)\b|,? (?:but|because|what|which|can|do)\b|$)"
)
_NO_ALLERGY = re.compile(
    r"\b(?:no|not any|without)(?: known| drug| medicine)* allerg(?:y|ies)\b|"
    r"\b(?:not|never been|don't have any|do not have any) (?:allergic|allergies)\b(?: to anything)?"
    r"(?! to)"
)
_NOT_ALLERGIC_TO = re.compile(r"\bnot allergic to (?!anything)[\w' -]+")
_ALLERGY = re.compile(rf"\ballerg(?:ic|y|ies) (?:to|is|are|include)\s+(?P<what>.+?){_END}")
_ALLERGY_NOUN = re.compile(
    r"\b(?:have|has|got) (?:an? )?(?P<what>[\w' -]{2,40}?) allerg(?:y|ies)\b"
)
# Words that make "I have a ... allergy" name an allergen instead of asking for allergy relief.
ALLERGENS = re.compile(
    r"\b(?:pea)?nuts?\b|latex|dyes?\b|gluten|wheat|soy|shellfish|fish|eggs?|milk|dairy|sulfa|"
    r"penicillin|adhesives?|wool|corn|lactose|iodine|fragrances?|perfumes?|pollen|dust"
)
_NOT_MEDICINE = re.compile(
    r"\$|budget|diet|medicare|medicaid|\bplan\b|phone|hold|vacation|way\b|income|aetna|"
    r"healthspring|care of|look|computer|website"
)
_NO_MEDS = re.compile(
    r"\b(?:not (?:taking|on)|don't take|do not take) (?:any(?:thing)?|other)(?: other)?"
    r"(?: medicines?| medications?| meds| drugs)?|"
    r"\bno (?:other |current )*(?:medicines?|medications?|meds|prescriptions?|drugs)\b"
)
_MEDS = re.compile(
    r"\b(?:i(?:'m| am)? (?:already |also |currently |now |regularly )*(?:take|taking|on|using)|"
    r"i've been taking|my (?:medicines?|medications?|meds) (?:is|are|include))\s+"
    rf"(?P<what>.+?){_END}"
)
# Only the member's own statement counts. "What can my passenger take?" says nothing about them.
_NOT_PILOT = re.compile(
    r"\b(?:i(?:'m| am) (?:not (?:a pilot|flying)|(?:only |just )?(?:a|the) passenger)|"
    r"i (?:don't|do not|never) fly)\b"
)
_PILOT = re.compile(
    r"\b(?:i(?:'m| am) an? (?:\w+ )?(?:pilot|aviator|flight instructor)|pilots?|aviators?|aviation|"
    r"cockpit|flying|fly|aircraft|(?:my|a|the|before|after) flight|airplane)\b"
)
_BEFORE = re.compile(
    r"\b(?:taken|used|had|tried) (?P<what>.{0,60}?)\s*(?:before|many times|for years)\b"
    r"(?:,? (?:with|and|had|without)[\w ]{0,12}side effects)?|"
    r"\bno side effects\b"
)
_NEVER = re.compile(r"\b(?:never|haven't|have not|first time)\b")
_APPROVED = re.compile(
    r"\b(?:doctor|dr|pharmacist|provider|physician|nurse)\b.{0,30}"
    r"\b(?:approved?|ok(?:ay)?(?:'?e?d)?|said (?:it's |it is |that's )?(?:ok(?:ay)?|fine|yes)|"
    r"told me to|cleared)\b"
)
_REFILL = re.compile(r"\b(?:refill|restock\w*|replac(?:e|es|ing) (?:what|the one|mine|my))\b")
_CONDITIONS = {
    r"kidney (?:disease|problems?|failure)|bad kidneys": "kidney disease",
    r"liver (?:disease|problems?)|cirrhosis": "liver disease",
    r"high blood pressure|hypertension": "high blood pressure",
    r"bleeding (?:disorder|problems?)|hemophilia": "bleeding disorder",
}
_NONE = re.compile(r"(?:no|none|nope|neither|nothing|no to both|none of (?:those|them))\W*")
_JUNK = re.compile(r"\b(?:the|a|an|my|some|any|medicines?|medications?|every ?day|daily|it|this)\b")


class ProfileUpdate(BaseModel):
    allergies: list[str] | None = None
    allergy_classes: list[str] = Field(default_factory=list)
    medications: list[str] | None = None
    unrecognized_medications: list[str] = Field(default_factory=list)
    conditions: list[str] = Field(default_factory=list)
    is_pilot: bool | None = None
    used_before: list[str] | None = None  # [] means "the item we are talking about"
    plan: PlanName | None = None
    approved: bool = False
    refill: bool = False  # the item replaces a medicine they already take
    skipped: bool = False

    @property
    def found(self) -> bool:
        return self != ProfileUpdate()


def _split(text: str) -> list[str]:
    parts = re.split(r"[,;&/+]|\b(?:and|or|plus|with)\b", text)
    cleaned = (re.sub(r"\s+", " ", _JUNK.sub(" ", p)).strip(" .!?'") for p in parts)
    return [p[:40] for p in cleaned if len(p) > 1]


def _names(text: str, registry: Registry) -> tuple[list[str], list[str]]:
    """Known ingredients, and the member's own words for everything else."""
    known: list[str] = []
    other: list[str] = []
    for part in _split(text):
        names, unknown = registry.read_list(part)
        if not names and (item := re.search(r"\b\d{4}\b", part)) and registry.catalog.get(item[0]):
            names, unknown = registry.contents(item[0]).names, []
        known += [n for n in names if n not in known]
        other += unknown if names else [part]
    return known, other


_REQUEST = re.compile(
    r"(?:\s*,\s*(?:(?:and|but|so)\s+)?|\s+(?:and|but|so)\s+)(?=(?:"
    r"i(?:['’]d| would)? (?:also )?(?:need|want|like|can['’]?t|cannot|could use|have trouble|"
    r"struggle|feel)|i(?:['’]m| am) (?:looking|trying|after|having)|(?:can|could|would) you|"
    r"please|help me|find me|show me|recommend|looking for|what|which)\b)",
    re.I,
)


def clauses(text: str) -> str:
    """Start a new sentence where a request begins. Speech-to-text often writes a comma there, and
    "I take warfarin, I need help sleeping" must not read as a list of two medicines."""
    return _REQUEST.sub(". ", text)


def read_profile(text: str, registry: Registry, asked: bool = False) -> tuple[ProfileUpdate, str]:
    """Return what the member told us and the rest of the message.

    ``asked`` means we just asked about allergies and medicines, so a bare "none" answers both.
    """
    rest = " " + clauses(text).lower().replace("’", "'").strip()
    update = ProfileUpdate()

    if asked and _NONE.fullmatch(rest.strip()):
        return ProfileUpdate(allergies=[], medications=[]), ""
    if asked and re.fullmatch(r"(?:skip|rather not say|prefer not to say)\W*", rest.strip()):
        return ProfileUpdate(skipped=True), ""
    if re.search(r"\b(?:no|none|not)\b.{0,20}allerg\w+ (?:or|and|nor) (?:medic|meds|prescr)", rest):
        return ProfileUpdate(allergies=[], medications=[]), ""

    def take(pattern: re.Pattern, keep: bool = False) -> re.Match | None:
        nonlocal rest
        match = pattern.search(rest)
        if match and not keep:
            rest = rest[: match.start()] + " " + rest[match.end() :]
        return match

    take(_NOT_ALLERGIC_TO)
    if take(_NO_ALLERGY):
        update.allergies = []
    for pattern in (_ALLERGY, _ALLERGY_NOUN):
        before = rest
        if m := take(pattern):
            classes = registry.find_classes(m["what"])
            known, other = _names(m["what"], registry)
            other = [o for o in other if not registry.find_classes(o)]
            if pattern is _ALLERGY_NOUN and not (known or classes or ALLERGENS.search(m["what"])):
                rest = before  # "I have a bad allergy" names no allergen
                continue
            update.allergies = [*(update.allergies or []), *known, *other]
            update.allergy_classes = classes
    if take(_NO_MEDS):
        update.medications = []
    question = re.search(r"\b(?:can|should|could|may) i\b|\bif i(?:'m| am)? tak", rest)
    before = rest
    if not question and (m := take(_MEDS)):
        known, other = _names(m["what"], registry)
        vague = _NOT_MEDICINE.search(m["what"]) or re.fullmatch(
            r"(?:\W|\d|one|two|them|that|those)*", m["what"]
        )
        if known or (other and not vague):
            update.medications = known
            update.unrecognized_medications = other
        else:
            rest = before
    if registry.is_blood_thinner(rest) and not update.unrecognized_medications:
        update.unrecognized_medications = ["a blood thinner"]
    has = re.search(r"\b(?:i have|i've got|with my|my)\b", rest)
    if has and not re.search(r"\b(?:something|anything|what|find|show|need)\b", rest):
        update.conditions = [name for p, name in _CONDITIONS.items() if re.search(p, rest)]

    if take(_NOT_PILOT):
        update.is_pilot = False
    elif _PILOT.search(rest):
        update.is_pilot = True
        rest = re.sub(
            r"\b(?:i(?:'m| am) an? (?:\w+ )?(?:pilot|aviator|flight instructor)|i(?:'m| am) flying|"
            r"(?:and |but )?(?:i )?(?:need|want|have) to fly)\b(?: (?:tomorrow|today|tonight))?",
            " ",
            rest,
        )
    if "aetna" in rest:
        update.plan = "Aetna_Better_Health_OTC"
        rest = re.sub(
            r"\b(?:i have|i'm on|my plan is|with|on)? ?aetna(?: better health)?\b", " ", rest
        )
    elif re.search(r"\b(?:i have|i'm on|my plan is|switch to|use) healthspring\b", rest):
        update.plan = "HealthSpring_2026_Flex"
        rest = re.sub(r"\b(?:i have|i'm on|my plan is|switch to|use) healthspring\b", " ", rest)
    if not _NEVER.search(rest) and (m := take(_BEFORE)):
        update.used_before = registry.find(m["what"] or "")
        for number in re.findall(r"\b\d{4}\b", m["what"] or ""):
            if registry.catalog.get(number):
                update.used_before += registry.contents(number).names
    if take(_APPROVED):
        update.approved = True
    elif _REFILL.search(rest):
        update.refill = True
    if not update.found:
        return update, text
    rest = re.sub(r"\bi'(?:m|ve)\b", " ", rest)
    rest = re.sub(r"^(?:\W|\b(?:and|but|so|i|also|a|as)\b)+|\s+(?=\s)", "", rest).strip()
    if not re.search(r"[a-z0-9]{2}", rest) or (
        (update.approved or update.refill) and not re.search(r"\d", rest)
    ):
        return update, ""
    return update, rest


def apply(profile: MemberProfile, update: ProfileUpdate) -> None:
    """Add what we learned. New details never erase allergies the member already gave."""

    def merge(old: list[str] | None, new: list[str]) -> list[str]:
        return list(dict.fromkeys([*(old or []), *new]))

    if update.allergies is not None:
        profile.allergies = merge(profile.allergies, update.allergies)
    profile.allergy_classes = merge(profile.allergy_classes, update.allergy_classes)
    if update.medications is not None:
        profile.medications = merge(profile.medications, update.medications)
    profile.unrecognized_medications = merge(
        profile.unrecognized_medications, update.unrecognized_medications
    )
    profile.conditions = merge(profile.conditions, update.conditions)
    if update.is_pilot is not None:
        profile.is_pilot = update.is_pilot
    if update.plan:
        profile.plan = update.plan
    if update.used_before:
        profile.used_before = merge(profile.used_before, update.used_before)


def describe(profile: MemberProfile) -> str:
    """The profile as plain sentences, for the supplement checks. No name or number is in it."""
    known = [*(profile.medications or []), *profile.unrecognized_medications]
    allergic = [*(profile.allergies or []), *profile.allergy_classes]
    said = [f"I take {', '.join(known)}"] if known else []
    said += [f"I am allergic to {', '.join(allergic)}"] if allergic else []
    return ". ".join([*said, *(f"I have {c}" for c in profile.conditions)])
