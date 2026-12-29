"""California rules: Proposition 65 warnings and the age limit for dextromethorphan."""

from __future__ import annotations

from datetime import date
from functools import lru_cache

import yaml

from src.safety.guard import CheckResult
from src.safety.registry import DATA_DIR, Contents, Registry

ADULT = 18
AGE_NOTICE = (
    "California: not for sale to anyone under 18 without a prescription. The seller must check ID."
)
ASPIRIN_NOTICE = (
    "Do not use aspirin in the last three months of pregnancy unless your doctor tells you to."
)
_HARM = {"cancer": "cancer", "reproductive": "birth defects or other reproductive harm"}


@lru_cache(maxsize=1)
def california() -> dict:
    return yaml.safe_load((DATA_DIR / "california.yaml").read_text(encoding="utf-8"))


def warning_text(contents: Contents) -> str:
    """The long-form safe harbor warning (27 CCR 25603(a)), without the word "WARNING:"."""
    listed = california()["prop65"]
    by_harm: dict[str, list[str]] = {}
    for name in contents.names:
        if row := listed.get(name):
            by_harm.setdefault(row["harm"], []).append(row["listed_as"])
    if not by_harm:
        return ""
    # 25603(a)(2)(E): "chemicals including" may be left out when there is a single chemical.
    single = sum(map(len, by_harm.values())) == 1
    parts = [
        f"{' and '.join(chemicals)}, which {'is' if len(chemicals) == 1 else 'are'} known to the "
        f"State of California to cause {_HARM[harm]}"
        for harm, chemicals in sorted(by_harm.items())
    ]
    return (
        f"This product can expose you to {'' if single else 'chemicals including '}"
        f"{', and '.join(parts)}. For more information go to www.P65Warnings.ca.gov."
    )


def adults_only(contents: Contents) -> bool:
    return any(name in california()["age_18"] for name in contents.names)


def notices(contents: Contents) -> list[str]:
    """Notices other than the Proposition 65 warning that belong beside an item."""
    out = [AGE_NOTICE] if adults_only(contents) else []
    return out + ([ASPIRIN_NOTICE] if "aspirin" in contents.names else [])


def age_on(birth_date: date, today: date) -> int:
    before_birthday = (today.month, today.day) < (birth_date.month, birth_date.day)
    return today.year - birth_date.year - before_birthday


def check(cart: dict[str, int], under_18: bool, registry: Registry) -> CheckResult:
    findings, advice = [], []
    for number in cart:
        contents = registry.contents(number)
        if adults_only(contents):
            if under_18:
                findings.append(
                    f"California doesn't allow item {number}, which contains dextromethorphan, to "
                    "be sold to anyone under 18 without a prescription."
                )
            else:
                advice.append(f"Item {number}: {AGE_NOTICE}")
        if text := warning_text(contents):
            advice.append(f"Item {number}: WARNING: {text}")
    return CheckResult(findings=findings, advice=advice)
