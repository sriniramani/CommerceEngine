"""Contracts shared by the Creative Studio agents."""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field


class CampaignStatus(StrEnum):
    RUNNING = "RUNNING"
    PENDING_REVIEW = "PENDING_REVIEW"
    ESCALATED = "ESCALATED"  # still failing checks after the last retry
    APPROVED = "APPROVED_FOR_EXPORT"
    REJECTED = "REJECTED"
    FAILED = "FAILED"  # an agent crashed or the model did not answer


class ComplianceStatus(StrEnum):
    PASS = "PASS"
    FAIL_RETRYABLE = "FAIL_RETRYABLE"
    FAIL_ESCALATE = "FAIL_ESCALATE"


class Channel(StrEnum):
    CATALOG = "CATALOG"
    EMAIL = "EMAIL"
    LANDING_PAGE = "LANDING_PAGE"
    DIRECT_MAIL = "DIRECT_MAIL"
    PAID_SOCIAL = "PAID_SOCIAL"


class CampaignBrief(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    plan_year: int = 2026
    audience: str = "Medicare plan members with an OTC allowance"
    channels: list[Channel] = Field(min_length=1)
    categories: list[str] = Field(min_length=1)
    item_numbers: list[str] = Field(default_factory=list)  # empty: the strategist chooses
    copy_engine: Literal["template", "llm"] = "template"


class CreativePlan(BaseModel):
    message: str
    item_numbers: list[str] = Field(min_length=1)
    fact_ids: list[str] = Field(min_length=1)


class ClaimItem(BaseModel):
    text: str = Field(min_length=1)
    citation_ref_ids: list[str] = Field(min_length=1)


class CopyAsset(BaseModel):
    channel: Channel
    headline: ClaimItem
    body: list[ClaimItem] = Field(min_length=1)
    call_to_action: ClaimItem

    def claims(self) -> list[tuple[str, ClaimItem]]:
        body = [(f"body[{n}]", claim) for n, claim in enumerate(self.body)]
        return [("headline", self.headline), *body, ("call_to_action", self.call_to_action)]


class VisualSpec(BaseModel):
    channel: Channel
    template: str
    aspect_ratio: str
    palette: dict[str, str]
    image_prompt: str
    accessibility_notes: str


class ComplianceIssue(BaseModel):
    rule_id: str
    severity: Literal["BLOCKER", "WARNING"]
    location: str
    description: str
    suggested_fix: str


class Verdict(StrEnum):
    APPROVED = "APPROVED"
    NEEDS_REVISION = "NEEDS_REVISION"


class ComplianceReport(BaseModel):
    status: ComplianceStatus
    issues: list[ComplianceIssue] = Field(default_factory=list)
    verified_citations: int = 0
    semantic_audit: Literal["passed", "failed", "not_run"] = "not_run"
    copy_verdict: Verdict = Verdict.APPROVED
    visuals_verdict: Verdict = Verdict.APPROVED


class Milestone(BaseModel):
    task: str
    owner: str
    start: date
    due: date


class LogEntry(BaseModel):
    at: datetime = Field(default_factory=datetime.now)
    agent: str
    attempt: int
    detail: str
    prompt: str = ""
    model: str = ""


class StudioState(BaseModel):
    """Everything about one campaign. Saved to the database after each agent."""

    campaign_id: str
    brief: CampaignBrief
    catalog_sha256: str
    status: CampaignStatus = CampaignStatus.RUNNING
    attempt: int = 0
    plan: CreativePlan | None = None
    assets: list[CopyAsset] = Field(default_factory=list)
    visuals: list[VisualSpec] = Field(default_factory=list)
    report: ComplianceReport | None = None
    timeline: list[Milestone] = Field(default_factory=list)
    log: list[LogEntry] = Field(default_factory=list)
