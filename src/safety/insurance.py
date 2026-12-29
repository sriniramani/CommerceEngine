"""Checks an order against the HealthSpring Flex rules or the Aetna Better Health OTC list."""

from __future__ import annotations

from collections.abc import Mapping
from functools import lru_cache

import yaml

from src.catalog.store import Catalog
from src.safety.registry import DATA_DIR, Registry
from src.safety.schemas import InsuranceVerificationResult, MemberProfile

CARDS = "Mastercard, Visa, Discover or American Express"


@lru_cache(maxsize=1)
def aetna_rules() -> dict:
    path = DATA_DIR / "aetna_better_health_il.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def verify(
    cart: Mapping[str, int],
    plan: str,
    catalog: Catalog,
    allowance_cents: int | None = None,
    apap_limit_exceeded: bool = False,
) -> InsuranceVerificationResult:
    """Raises on unknown items and out-of-range quantities, like ``Catalog.total``."""
    total = catalog.total(cart, allowance_cents)
    if plan == "Aetna_Better_Health_OTC":
        return _aetna(cart, total.subtotal_cents, apap_limit_exceeded)
    if plan != "HealthSpring_2026_Flex":
        raise ValueError(f"Unknown plan {plan}")
    products = [ln.product for ln in total.lines]
    left = total.remaining_cents
    over = max(0, -left) if left is not None else 0
    flagged = [p.item_number for p in products if p.part_b_d]
    dual = [p.item_number for p in products if p.dual_purpose]
    notes = ["Unused dollars don't roll over to the next quarter."]
    if left is None:
        notes.append("No allowance given, so what's left can't be worked out.")
    if over:
        notes.append(f"The amount over the allowance can be paid with {CARDS}.")
    if flagged:
        notes.append("Items marked * can't be bought with the benefit if Part B or D covers them.")
    if dual:
        notes.append("Dual-purpose items need a doctor's recommendation.")
    return InsuranceVerificationResult(
        plan_name="HealthSpring_2026_Flex",
        total_usd=total.subtotal_cents / 100,
        allowance_remaining_usd=None if left is None else max(0, left) / 100,
        out_of_pocket_usd=over / 100,
        part_b_d_flagged_items=flagged,
        dual_purpose_items=dual,
        eligible=True,
        notes=notes,
    )


def _aetna(
    cart: Mapping[str, int], subtotal_cents: int, apap_limit_exceeded: bool
) -> InsuranceVerificationResult:
    rules, violations, covered = aetna_rules(), [], set()
    for row in rules["covered"]:
        numbers = [n for n in cart if n in row["items"]]
        covered |= set(numbers)
        limit = row.get("limit")
        if numbers and limit:
            amount = sum(cart[n] for n in numbers) * limit["units_per_package"]
            if amount > limit["max"]:
                violations.append(
                    f"{row['listed_as']}: {amount} {limit['unit']} is over the limit of "
                    f"{limit['max']} per {limit['per']} (item {', '.join(numbers)})"
                )
    if apap_limit_exceeded:
        violations.append("OTC acetaminophen: over 4 g a day if every product is used fully")
    missing = [n for n in cart if n not in covered]
    notes = [
        "Aetna Better Health requires a prescription for every OTC product.",
        "Prices shown are from the HealthSpring booklet, not Aetna.",
    ]
    if missing:
        notes.append(f"Not on Aetna's list: item {', '.join(missing)}.")
    return InsuranceVerificationResult(
        plan_name="Aetna_Better_Health_OTC",
        total_usd=subtotal_cents / 100,
        qll_violations=violations,
        not_covered_items=missing,
        prescription_required=True,
        eligible=not violations and not missing,
        notes=notes,
    )


def verify_for(
    cart: Mapping[str, int],
    profile: MemberProfile,
    registry: Registry,
    allowance_cents: int | None,
    apap_limit_exceeded: bool,
) -> InsuranceVerificationResult:
    return verify(cart, profile.plan, registry.catalog, allowance_cents, apap_limit_exceeded)
