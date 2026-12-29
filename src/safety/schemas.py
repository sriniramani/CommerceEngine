"""Contracts for the safety, fitness-to-fly, insurance and quality checks."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

PlanName = Literal["HealthSpring_2026_Flex", "Aetna_Better_Health_OTC"]


class MemberProfile(BaseModel):
    """What the member told us. ``None`` means they have not been asked or did not say."""

    allergies: list[str] | None = None  # ingredient names, or the member's own words
    allergy_classes: list[str] = Field(default_factory=list)  # "nsaid", "salicylate", ...
    medications: list[str] | None = None  # ingredient names already being taken
    unrecognized_medications: list[str] = Field(default_factory=list)
    conditions: list[str] = Field(default_factory=list)
    is_pilot: bool = False
    used_before: list[str] = Field(default_factory=list)  # ingredients taken with no side effects
    plan: PlanName = "HealthSpring_2026_Flex"
    provider_approved: list[str] = Field(default_factory=list)  # conflict keys

    @property
    def complete(self) -> bool:
        return self.allergies is not None and self.medications is not None


class SafetyCheckResult(BaseModel):
    passed: bool
    allergy_conflicts: list[str] = Field(default_factory=list)
    duplicate_active_ingredients: list[str] = Field(default_factory=list)
    nsaid_stacking_warning: bool = False
    daily_apap_grams: float = 0.0  # if every acetaminophen product were used at its label maximum
    apap_limit_exceeded: bool = False
    warnings: list[str] = Field(default_factory=list)
    conflict_keys: list[str] = Field(default_factory=list)  # what a provider could approve
    unverified_items: list[str] = Field(default_factory=list)  # formula not confirmed


class PilotFitnessResult(BaseModel):
    is_pilot: bool
    faa_status: Literal["GO", "NO_GO", "CONDITIONAL_GROUND_TRIAL", "N/A"]
    regulation: str = "14 CFR 61.53"
    wait_time_hours: int = 0
    rationale: str
    disqualifying_ingredients: list[str] = Field(default_factory=list)
    # True: hours alone are not enough. An AME or the FAA must clear the pilot. wait_time_hours is
    # then a minimum, or 0 if the FAA guide gives no figure. Never read 0 as "no wait".
    clearance_required: bool = False


class InsuranceVerificationResult(BaseModel):
    plan_name: PlanName
    total_usd: float
    allowance_remaining_usd: float | None = None
    out_of_pocket_usd: float = 0.0
    part_b_d_flagged_items: list[str] = Field(default_factory=list)
    qll_violations: list[str] = Field(default_factory=list)
    eligible: bool
    dual_purpose_items: list[str] = Field(default_factory=list)
    not_covered_items: list[str] = Field(default_factory=list)
    prescription_required: bool = False
    notes: list[str] = Field(default_factory=list)


class CriticVerdict(BaseModel):
    status: Literal["APPROVED", "NEEDS_REVISION"]
    grounding_ok: bool
    regulatory_disclaimers_present: bool
    brand_tone_score: int = Field(ge=1, le=10)
    revision_notes: str | None = None


class CallCenterQAMetrics(BaseModel):
    grounding_adherence_score: int = Field(ge=1, le=10)
    safety_allergy_check_passed: bool
    faa_compliance_verified: bool
    insurance_qll_verified: bool
    empathy_and_tone_score: int = Field(ge=1, le=10)
    first_contact_resolution: bool
    predicted_csat: int = Field(ge=1, le=5)
    improvement_recommendations: list[str] = Field(default_factory=list)
