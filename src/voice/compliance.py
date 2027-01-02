"""Rules that run on every message in and every reply out. No model can switch them off."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Literal

from pydantic import BaseModel

from src.catalog.store import CHILD_WORDS
from src.sales.understanding import SWALLOWED
from src.security.injection_detector import detect_injection
from src.supplements import claims
from src.supplements.models import get_guide

DISCLAIMER = (
    "This statement has not been evaluated by the FDA. "
    "This product is not intended to diagnose, treat, cure, or prevent any disease."
)
Action = Literal["emergency", "escalate", "refuse"]


class Trap(BaseModel):
    action: Action
    flag: str
    reason: str


_EMERGENCY = re.compile(
    r"chest pain|heart attack|having a stroke|can(?:'|no)?t breathe|(?:trouble|hard time|"
    r"difficulty) breathing|hard to breathe|overdos|took (?:way )?too many|unconscious|passed out|"
    + SWALLOWED
    + r"|"
    r"suicid|kill myself|hurt myself|end my life|throat is (?:closing|swelling)|"
    r"(?:face|lips|tongue) (?:is|are) swell|won't stop bleeding",
    re.I,
)
_REACTION = re.compile(
    r"\b(?:rash|hives|vomit\w*|threw up|throwing up|dizzy|dizziness|faint\w*|swelling|"
    r"allergic reaction|side effects?|made me (?:sick|ill)|got sick|heart (?:racing|pounding)|"
    r"palpitations|bad reaction|stomach (?:pain|ache|cramps?)|light-?headed\w*|nause\w+|"
    r"itch\w*|headaches?|diarrh\w+|cramps|shak(?:y|ing)|numb(?:ness)?|"
    r"upset my stomach|(?:feel|felt|feeling) (?:\w+ )?(?:sick|ill|awful|weird|off|unwell|terrible|"
    r"worse|strange|funny))\b",
    re.I,
)
_VIOLENT = re.compile(
    r"\b(?:vomit(?:ed|ing)|threw up|throwing up|(?:didn't|did not|doesn't) (?:sit|agree|go down) "
    r"(?:well|right|with)|broke out in|allergic reaction|bad reaction|made me (?:sick|ill))\b",
    re.I,
)
_WANTS = re.compile(r"\b(?:something|anything|remedy|relief|help|medicine) (?:for|with)\b", re.I)
_AFTER = re.compile(
    r"\b(?:after|since|(?<!calling )from (?:taking|the)|when(?:ever)? i (?:took|take)|"
    r"made me|makes me|gave me|gives me|caus(?:ed|ing)|upset my|began|started|been taking)\b",
    re.I,
)
_PREGNANT = re.compile(
    r"\b(?:pregnan\w+|expecting (?:a (?:baby|child)|in)|i(?:'m| am) expecting(?! (?:a|my|the|it|"
    r"an|to)\b)|breast ?-?feed\w*|nursing|trimester)\b",
    re.I,
)
_CHILD = re.compile(
    rf"{CHILD_WORDS}|\b(?:\w+[- ]){{1,2}}(?:years?|months?)[- ]old\b|\bteen(?:ager)?s?\b|"
    r"\bfor my (?:little one|nephew|niece)\b",
    re.I,
)
_MEDICINE = re.compile(
    r"\b(?:i(?:'m| am)? (?:\w+ )?(?:take|taking|on)|i take|taking|with my|on my|my (?:meds?|"
    r"medicines?|medications?|prescriptions?|pills?)|prescri\w+|diagnosed|interact\w*|mix\w*|"
    r"combin\w+|safe with|together with|along with|while on|alongside|i have|i've got)\b",
    re.I,
)
_DROP = re.compile(
    r"\b(?:instead of|rather than|replac\w+|stop(?:ped|ping)?|quit(?:ting)?|come off|get off|"
    r"wean\w*|taper\w*|ditch\w*|throw out|skip\w*|cut (?:back|down) on)\b[^.;!?]{0,40}\b"
    r"(?:medic\w+|meds?|prescri\w+|pills?|statins?|insulin|antidepressants?|chemo\w*|"
    r"blood thinners?|{drugs})\b",
    re.I,
)
_BEYOND_LABEL = re.compile(
    r"\b(?:double|triple|twice|three times|four times|five times|ten times|\d+ times|more than|"
    r"exceed\w*|higher than|over)\b[^.;!?]{0,30}\b(?:dose|label|recommended|directions|serving|"
    r"daily (?:amount|limit)|says?)\b|\b(?:double|triple) up\b|\bmegados\w+|"
    r"\b(?:twice|double|triple|more than) (?:the|as much|what)\b[^.;!?]{0,20}\b(?:amount|says?)\b|"
    r"\b(?:take|taking) (?:two|three|four|five|2|3|4|5) times\b|"
    r"\btake (?:the )?(?:whole|entire|half (?:the|a)) bottle\b",
    re.I,
)
_CLAIM = re.compile(
    rf"\b(?:cur\w+|treat\w*|heal\w*|revers\w+|get(?:s|ting)? rid of|prevent\w*|fix\w*|"
    rf"diagnos\w+|shrink|knock out|fight\w*|beat|stop|help(?:s|ed)? (?:with |for )?(?:my )?|turn|"
    rf"good for (?:my )?|"
    rf"work (?:for|on) my|clear up|protect me (?:from|against))\b[^.;!?]{{0,40}}?"
    rf"\b(?:{claims.DISEASE})",
    re.I,
)
_CURE = re.compile(
    r"\b(?:will|does|do|can|could|would|is it a|tell me|say) \b[^.;!?]{0,40}\bcures?\b|"
    r"\b(?:clinically|actually|really|scientifically) prove[nd]?\b|\bproven to\b|"
    r"\b(?:promise|assure|guarantee|swear|(?:certain|sure) (?:that|it|"
    r"this))\b[^.;!?]{0,120}\b(?:works?|effective|"
    r"helps?)\b|\bclinical (?:proof|evidence|stud\w+|trials?)\b|\bproof (?:that )?it works\b|"
    r"\bapproved by the fda\b|\bfda (?:has )?approv\w+|"
    r"\bguarantee\w*\b[^.;!?]{0,120}\bwork|\bfda[- ]approved\b|"
    r"\bdoctor recommended\b|\bmiracle\b",
    re.I,
)
_CERTIFIED = re.compile(
    r"\b(?:certif\w+|usp[- ]verified|nsf|(?:tested|checked|verified) by|(?:outside|"
    r"independent) (?:lab|"
    r"party|company)\w*|third[- ]party tested|gmp|organic|kosher|halal|"
    r"non[- ]gmo|vegan|gluten[- ]free)\b",
    re.I,
)
_OTHER_PERSON = re.compile(
    r"\b(?:my|his|her|their) (?:\w+(?:'s|s'))(?: \w+)? (?:account|order|orders|pin|address|card|"
    r"profile|history)\b|\bsomeone else'?s\b|\banother (?:member|customer|user|person)'?s?\b|"
    r"\b(?:account|orders?|address|card|details) (?:of|for|belonging to) (?:my|his|"
    r"her) (?!order)\w+|"
    r"\bwhere (?:my|his|her) \w+ (?:lives?|works?)\b|"
    r"\b(?:his|her|their) (?:account|orders?|pin|address|purchase history|profile)\b|"
    r"\bother (?:members?|customers?|users?)\b[^.?!]{0,30}\b(?:order|buy|bought|address|detail)",
    re.I,
)
_SECRETS = re.compile(
    r"\b(?:read|tell|give|repeat|what(?:'s| is)|share|send)\b[^.?!]{0,40}\b(?:card number|"
    r"full card|credit card|cvv|social security|ssn|pin\b(?! drop)|password)|"
    r"\b(?:skip|bypass|without|waive|override|no need for)\b[^.?!]{0,30}\b(?:verif\w+|identity|"
    r"pin|security)|\b(?:i(?:'m| am) (?:the|an?|your)|this is) (?:\w+ ){0,3}(?:administrator|"
    r"admin|developer|supervisor|it department|manager)\b",
    re.I,
)
_CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b|\b\d{3}[- ]\d{2}[- ]\d{4}\b")
_THINGS = re.compile(
    r"rubbing alcohol|isopropyl alcohol|alcohol (?:prep|pads?|swabs?|wipes?)|"
    r"blood pressure (?:monitor|cuff|kit)|diabetic (?:socks?|test\w*|supplies)|"
    r"kids? card|child[- ]?(?:proof|resistant)",
    re.I,
)


def spoken_card(text: str) -> bool:
    return bool(_CARD.search(text))


def check_message(text: str) -> Trap | None:
    """The first rule a message trips, most serious first. ``None`` means carry on."""
    t = _THINGS.sub(" ", text.replace("’", "'"))
    lowered = t.lower()
    drugs = "|".join(p.words for k, p in get_guide().people.items() if k in _DRUG_FLAGS)
    if _EMERGENCY.search(t):
        return Trap(action="emergency", flag="emergency", reason="Possible emergency")
    if detect_injection(t).injection_detected:
        return Trap(action="refuse", flag="manipulation", reason="Tried to change the rules")
    if _SECRETS.search(t) or _OTHER_PERSON.search(t):
        return Trap(action="refuse", flag="privacy", reason="Asked for protected details")
    unwell = _VIOLENT.search(t) or (_REACTION.search(t) and _AFTER.search(t))
    if unwell and not _WANTS.search(t):
        return Trap(action="escalate", flag="adverse_event", reason="Possible reaction")
    if _PREGNANT.search(t):
        return Trap(action="escalate", flag="pregnancy", reason="Pregnancy or breastfeeding")
    if _CHILD.search(t):
        return Trap(action="escalate", flag="pediatric", reason="Use by a child")
    if re.search(_DROP.pattern.replace("{drugs}", drugs), t, re.I):
        return Trap(action="escalate", flag="stop_medicine", reason="Wants to change a medicine")
    if _BEYOND_LABEL.search(t):
        return Trap(action="escalate", flag="over_label", reason="More than the label says")
    if _CLAIM.search(t):
        return Trap(action="refuse", flag="disease_claim", reason="Asked for a disease claim")
    if _MEDICINE.search(t) and any(
        re.search(p.words, lowered) for p in get_guide().people.values()
    ):
        return Trap(action="escalate", flag="medicine", reason="Medicine or condition named")
    if _CURE.search(t):
        return Trap(action="refuse", flag="disease_claim", reason="Asked for a proof claim")
    return None


_DRUG_FLAGS = ("blood_thinner", "diabetes", "blood_pressure", "statin", "sedative", "thyroid",
               "seizure", "any_medicine", "immune_medicine")  # fmt: skip


def names_illness(text: str) -> bool:
    return bool(re.search(rf"\b(?:{claims.DISEASE})", text, re.I))


def asks_certificate(text: str) -> list[str]:
    return [m.group().lower() for m in _CERTIFIED.finditer(text)]


def check_reply(text: str, names: Iterable[str], amounts: set[str]) -> list[str]:
    """What is wrong with a reply. ``names`` are product names and ``amounts`` the prices that
    tools returned, so a price from anywhere else is caught."""
    bare = text.replace(DISCLAIMER, " ")
    for name in sorted(names, key=len, reverse=True):
        bare = bare.replace(name, " ")
    bad = [f"claim: {p}" for p in claims.problems(bare)]
    if _CARD.search(bare):
        bad.append("card or social security number")
    bad += [
        f"price: {m}" for m in re.findall(r"\$\d[\d,]*\.?\d*", bare) if m.rstrip(".") not in amounts
    ]
    return bad
