"""Pydantic contracts shared by every agent, skill and cloud runtime."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from src.safety.schemas import (  # noqa: F401  (re-exported for the cloud runtimes)
    CallCenterQAMetrics,
    CriticVerdict,
    InsuranceVerificationResult,
    MemberProfile,
    PilotFitnessResult,
    PlanName,
    SafetyCheckResult,
)

Verdict = Literal["PASS", "ADVICE", "NEEDS_CLINICIAN", "BLOCK", "NOT_APPLICABLE", "ERROR"]
AgeGroup = Literal["under_18", "18_to_64", "65_plus"]


class CheckContext(BaseModel):
    """Everything a check may ask for. It holds clinical flags only, never who the member is."""

    model_config = ConfigDict(extra="forbid")

    cart: dict[str, int] = Field(default_factory=dict)
    allergies: list[str] = Field(default_factory=list)
    allergy_classes: list[str] = Field(default_factory=list)
    medications: list[str] = Field(default_factory=list)
    unrecognized_medications: list[str] = Field(default_factory=list)  # tok_rx_... tokens
    conditions: list[str] = Field(default_factory=list)
    problem: str = ""
    severity: Literal["mild", "moderate", "severe"] = "mild"
    age_group: AgeGroup = "65_plus"
    pregnant: bool = False
    is_pilot: bool = False
    self_check: list[bool] = Field(default_factory=list)
    used_before: list[str] = Field(default_factory=list)
    plan: PlanName = "HealthSpring_2026_Flex"
    in_california: bool = True  # the stricter rules apply unless the member says otherwise
    allowance_cents: int | None = None
    shown_text: str = ""


class SkillResult(BaseModel):
    verdict: Verdict
    findings: list[str] = Field(default_factory=list)
    advice: list[str] = Field(default_factory=list)
    items: list[str] = Field(default_factory=list)  # item numbers the findings are about
    data: dict[str, Any] = Field(default_factory=dict)


class SkillRun(BaseModel):
    """One traceable run of one skill."""

    skill: str
    version: str
    skill_sha256: str
    sources: str
    gate: str
    inputs_used: list[str]
    input_sha256: str
    duration_ms: float
    result: SkillResult


class CheckReport(BaseModel):
    trace_id: str
    cart_sha256: str
    verdict: Literal["PASS", "NEEDS_CLINICIAN", "BLOCK"]
    runs: list[SkillRun]

    def run(self, skill: str) -> SkillResult:
        return next(r.result for r in self.runs if r.skill == skill)
