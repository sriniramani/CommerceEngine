"""Four independent checks for a cart plus current medicines, and ``check_cart`` to combine them.

``allergy``, ``duplicates``, ``nsaids`` and ``acetaminophen`` don't depend on each other. The skills
in ``agents/skills`` run them one at a time; the chat runs them together.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence

from pydantic import BaseModel, Field

from src.safety.registry import Contents, Registry
from src.safety.schemas import MemberProfile, SafetyCheckResult

MAX_ACETAMINOPHEN_GRAMS = 4.0
CAUTION_CONDITIONS = ("kidney disease", "liver disease", "high blood pressure", "bleeding disorder")


def _allergy_matches(contents: Contents, profile: MemberProfile, registry: Registry) -> list[str]:
    allergies = profile.allergies or []
    bases = {registry.ingredients[a].base for a in allergies if a in registry.ingredients}
    classes = set(profile.allergy_classes)
    for name in allergies:
        if name in registry.ingredients:
            # Reactions often cross over within these groups, so treat the group as the allergy.
            groups = {"nsaid", "salicylate", "caine", "azole"}
            classes |= groups & set(registry.ingredients[name].classes)
    return [i.name for i in contents.ingredients if i.base in bases or classes & set(i.classes)]


class CheckResult(BaseModel):
    """Outcome of one check."""

    findings: list[str] = Field(default_factory=list)  # what is wrong
    advice: list[str] = Field(default_factory=list)  # what the member should know anyway
    conflict_keys: list[str] = Field(default_factory=list)  # what a clinician could approve
    ingredients: list[str] = Field(default_factory=list)
    unverified_items: list[str] = Field(default_factory=list)
    grams: float = 0.0


def _label(number: str, registry: Registry) -> str:
    product = registry.catalog.get(number)
    if product is None:
        raise KeyError(f"Item {number} is not in the catalog")
    return f"item {number}, {product.name.split(' (')[0]}"


def _sources(
    cart: Mapping[str, int], medications: Sequence[str], registry: Registry, asking: Sequence[str]
) -> dict[str, list[str]]:
    """Each ingredient (by its base name) and the different places it comes from.

    Two bottles of one item are one place, so quantity never counts as a duplicate.
    """
    found: dict[str, list[str]] = defaultdict(list)
    for number in cart:
        for i in registry.contents(number).ingredients:
            found[i.base].append(_label(number, registry))
    for name in asking:
        if name not in medications:
            found[registry.ingredients[name].base].append("the medicine you asked about")
    for name in medications:
        found[registry.ingredients[name].base].append("a medicine you already take")
    return {name: list(dict.fromkeys(places)) for name, places in found.items()}


def allergy(
    cart: Mapping[str, int],
    profile: MemberProfile,
    registry: Registry,
    asking_about: Sequence[str] = (),
) -> CheckResult:
    result = CheckResult()
    words = [a for a in profile.allergies or [] if a not in registry.ingredients]
    for number in cart:
        contents, label = registry.contents(number), _label(number, registry)
        for name in _allergy_matches(contents, profile, registry):
            verb = "may contain" if contents.basis == "uncertain" else "contains"
            related = name not in (profile.allergies or []) and not profile.allergy_classes
            why = ", which is related to your allergy" if related else ""
            result.findings.append(f"{label} {verb} {name}{why}")
            result.ingredients.append(name)
        product = registry.catalog.get(number)
        for word in words:
            if product and word in product.name.lower():
                result.findings.append(f"{label} names {word}")
        if contents.basis in ("uncertain", "unknown"):
            result.unverified_items.append(number)
    for name in asking_about:
        asked = Contents(basis="printed", ingredients=(registry.ingredients[name],))
        if _allergy_matches(asked, profile, registry):
            result.findings.append(f"{name} matches an allergy you told me about")
    if result.unverified_items:
        result.advice.append(
            f"The booklet doesn't print the full ingredients of item "
            f"{', '.join(result.unverified_items)}. Check the Drug Facts label before use."
        )
    if words and cart:
        result.advice.append(
            f"I can't check for {', '.join(words)} because the booklet doesn't list inactive "
            "ingredients. Check each label."
        )
    return result


def duplicates(
    cart: Mapping[str, int],
    medications: Sequence[str],
    registry: Registry,
    asking_about: Sequence[str] = (),
) -> CheckResult:
    result = CheckResult()
    for name, places in _sources(cart, medications, registry, asking_about).items():
        if len(places) > 1:
            result.ingredients.append(name)
            result.conflict_keys.append(f"duplicate:{name}")
            result.findings.append(f"**{name}** is in {' and in '.join(places)}.")
    return result


def nsaids(
    cart: Mapping[str, int],
    profile: MemberProfile,
    registry: Registry,
    asking_about: Sequence[str] = (),
) -> CheckResult:
    """More than one NSAID, by mouth or on the skin, and conditions that need extra care.

    Melatonin is here too, because NIH also warns people who take a blood thinner about it.
    """
    medications = profile.medications or []
    sources = _sources(cart, medications, registry, asking_about)
    names = sorted(n for n in sources if "nsaid" in registry.ingredients[n].classes)
    result = CheckResult(ingredients=names)
    thinner = any(registry.is_blood_thinner(m) for m in profile.unrecognized_medications)
    if thinner and "melatonin" in sources:
        result.ingredients = [*names, "melatonin"]
        result.conflict_keys.append("melatonin-bleeding")
        result.findings.append(
            "You mentioned a blood thinner. NIH says people who take one need medical supervision "
            "to use melatonin, so a clinician must agree first."
        )
    if len(names) > 1:
        result.conflict_keys.append(f"nsaid:{'+'.join(names)}")
        result.findings.append(
            f"{' and '.join(names)} are NSAID pain relievers. Using more than one raises the risk "
            "of serious side effects. Creams, gels and patches count too."
        )
    if names:
        bleeding = [c for c in profile.conditions if c == "bleeding disorder"]
        if thinner:
            bleeding.append("a blood thinner")
        if bleeding:
            result.conflict_keys.append(f"nsaid-bleeding:{'+'.join(names)}")
            result.findings.append(
                f"You mentioned {' and '.join(bleeding)}. {', '.join(names).capitalize()} can "
                "cause serious bleeding, so a clinician must agree first."
            )
        risks = [
            c for c in profile.conditions if c in CAUTION_CONDITIONS and c != "bleeding disorder"
        ]
        if risks:
            result.advice.append(
                f"You mentioned {' and '.join(risks)}. Ask your doctor or pharmacist before using "
                f"{', '.join(names)}."
            )
        if "aspirin" in medications:
            result.advice.append("Don't stop taking prescribed aspirin without medical advice.")
    return result


def acetaminophen(
    cart: Mapping[str, int], registry: Registry, conditions: Sequence[str] = ()
) -> CheckResult:
    """Total if every product were used at the most its label usually allows in a day.

    With liver disease a clinician must agree first, whatever the total.
    """
    result = CheckResult()
    for number in cart:
        contents = registry.contents(number)
        strength = contents.strength_of("acetaminophen")
        if strength is None:
            continue
        result.ingredients = ["acetaminophen"]
        if contents.max_acetaminophen_units:
            result.grams += strength * contents.max_acetaminophen_units / 1000
        else:
            result.advice.append(
                f"The dose of {_label(number, registry)} depends on the child's weight."
            )
    result.grams = round(result.grams, 2)
    if result.grams > MAX_ACETAMINOPHEN_GRAMS:
        result.findings.append(
            f"Used at the most each label usually allows, these add up to {result.grams:g} g of "
            "acetaminophen a day. The limit is 4 g."
        )
    if result.ingredients and "liver disease" in conditions:
        result.conflict_keys.append("acetaminophen-liver")
        result.findings.append(
            "You mentioned liver disease. Acetaminophen can harm the liver, so a clinician must "
            "agree first."
        )
    if result.ingredients:
        result.advice.append(
            "Never take more than 4 g (4,000 mg) of acetaminophen a day from all products. Follow "
            "the Drug Facts label, which may set a lower limit."
        )
    return result


def check_cart(
    cart: Mapping[str, int],
    profile: MemberProfile,
    registry: Registry,
    asking_about: Sequence[str] = (),
) -> SafetyCheckResult:
    """Run all four checks.

    ``passed`` is False for an allergy match, too much acetaminophen, or a duplicate or
    stacking risk that the member has not said a doctor or pharmacist approved.
    ``asking_about`` adds ingredients the member asks about without buying them.
    """
    a = allergy(cart, profile, registry, asking_about)
    d = duplicates(cart, profile.medications or [], registry, asking_about)
    n = nsaids(cart, profile, registry, asking_about)
    t = acetaminophen(cart, registry, profile.conditions)
    keys = d.conflict_keys + n.conflict_keys + t.conflict_keys
    too_much = t.grams > MAX_ACETAMINOPHEN_GRAMS
    unapproved = set(keys) - set(profile.provider_approved)
    return SafetyCheckResult(
        passed=not (a.findings or too_much or unapproved),
        allergy_conflicts=a.findings,
        duplicate_active_ingredients=d.ingredients,
        nsaid_stacking_warning=bool(n.findings),
        daily_apap_grams=t.grams,
        apap_limit_exceeded=too_much,
        warnings=d.findings + n.findings + t.findings + t.advice + n.advice + a.advice,
        conflict_keys=keys,
        unverified_items=a.unverified_items,
    )
