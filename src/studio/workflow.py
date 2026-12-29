"""Creative Studio graph.

strategist -> copywriter -> visual director -> auditor -> project manager -> review queue
                  ^                              |
                  +---- NEEDS_REVISION, up to 3 -+--> escalated to a person
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from datetime import date
from typing import TypedDict

from langgraph.graph import END, StateGraph

from src.catalog.store import Catalog
from src.studio import agents, auditor
from src.studio.schemas import (
    CampaignStatus,
    ComplianceReport,
    ComplianceStatus,
    LogEntry,
    StudioState,
    Verdict,
)
from src.utils.config import Config
from src.utils.llm_factory import DEFAULT_MODELS

logger = logging.getLogger(__name__)
MAX_RETRIES = 3


class _Graph(TypedDict):
    studio: StudioState


def audit(state: StudioState, catalog: Catalog, config: Config) -> ComplianceReport:
    """Run the audit tiers in order. Later tiers only run on copy that passed the earlier ones."""
    if state.plan is None:
        raise ValueError("The campaign has no plan to audit")
    allowed = set(agents.evidence(state.plan, catalog))
    issues = auditor.check_rules(state.brief, state.assets, catalog)
    citation_issues, verified = auditor.check_citations(state.brief, state.assets, catalog, allowed)
    issues += citation_issues
    semantic = "not_run"
    if not issues and state.brief.copy_engine == "llm":
        issues = auditor.check_meaning(
            state.assets, catalog, config.llm_provider, config.llm_timeout_seconds
        )
        semantic = "failed" if issues else "passed"
    visual_issues = auditor.check_visuals(state.brief, state.plan, state.visuals)
    copy_verdict = Verdict.NEEDS_REVISION if issues else Verdict.APPROVED
    visuals_verdict = Verdict.NEEDS_REVISION if visual_issues else Verdict.APPROVED
    issues = issues + visual_issues
    if not issues:
        status = ComplianceStatus.PASS
    elif visual_issues:
        status = ComplianceStatus.FAIL_ESCALATE  # layouts are fixed, so rewriting copy won't help
    elif state.attempt <= MAX_RETRIES and state.brief.copy_engine == "llm":
        status = ComplianceStatus.FAIL_RETRYABLE
    else:
        status = ComplianceStatus.FAIL_ESCALATE  # fixed wording would fail the same way again
    return ComplianceReport(
        status=status,
        issues=issues,
        verified_citations=verified,
        semantic_audit=semantic,
        copy_verdict=copy_verdict,
        visuals_verdict=visuals_verdict,
    )


def build_studio(catalog: Catalog, config: Config, save: Callable[[StudioState], None]):
    """Compile the graph. ``save`` is called after every agent."""

    def step(name: str, work: Callable[[StudioState], LogEntry]):
        def node(graph: _Graph) -> _Graph:
            state = graph["studio"].model_copy(deep=True)
            state.log.append(work(state))
            save(state)
            logger.info(f"Creative Studio {state.campaign_id}: {name} done")
            return {"studio": state}

        return node

    def strategist(state: StudioState) -> LogEntry:
        state.plan = agents.run_strategist(state.brief, catalog)
        detail = f"Featured items: {', '.join(state.plan.item_numbers)}"
        return LogEntry(agent="strategist", attempt=0, detail=detail)

    def copywriter(state: StudioState) -> LogEntry:
        state.attempt += 1
        if state.plan is None:
            raise ValueError("The strategist did not produce a plan")
        entry = LogEntry(agent="copywriter", attempt=state.attempt, detail="")
        if state.brief.copy_engine == "llm":
            state.assets = agents.llm_copy(
                state.brief,
                state.plan,
                catalog,
                state.report.issues if state.report else [],
                config.llm_provider,
                config.llm_timeout_seconds,
            )
            entry.prompt = agents.copy_prompt(state.brief, state.plan, catalog)
            entry.model = os.environ.get("LLM_MODEL") or DEFAULT_MODELS.get(config.llm_provider, "")
        else:
            state.assets = agents.template_copy(state.brief, state.plan, catalog)
        entry.detail = f"Wrote {len(state.assets)} pieces ({state.brief.copy_engine})"
        return entry

    def visual_director(state: StudioState) -> LogEntry:
        state.visuals = agents.run_visual_director(state.brief)
        detail = f"Assigned {len(state.visuals)} layouts"
        return LogEntry(agent="visual_director", attempt=state.attempt, detail=detail)

    def compliance(state: StudioState) -> LogEntry:
        state.report = audit(state, catalog, config)
        if state.report.status == ComplianceStatus.PASS:
            state.status = CampaignStatus.PENDING_REVIEW
        elif state.report.status == ComplianceStatus.FAIL_ESCALATE:
            state.status = CampaignStatus.ESCALATED
        found = "; ".join(f"{i.rule_id} {i.location}" for i in state.report.issues)
        detail = (
            f"Copy {state.report.copy_verdict}, visuals {state.report.visuals_verdict}: "
            f"{found or 'no issues'}"
        )
        return LogEntry(agent="compliance_auditor", attempt=state.attempt, detail=detail)

    def project_manager(state: StudioState) -> LogEntry:
        state.timeline = agents.run_project_manager(state.brief, date.today())
        detail = f"{len(state.timeline)} tasks, launch {state.timeline[-1].due}"
        return LogEntry(agent="project_manager", attempt=state.attempt, detail=detail)

    def after_audit(graph: _Graph) -> str:
        report = graph["studio"].report
        if report is not None and report.status == ComplianceStatus.PASS:
            return "plan"
        retry = report is not None and report.status == ComplianceStatus.FAIL_RETRYABLE
        return "retry" if retry else "done"

    graph = StateGraph(_Graph)
    graph.add_node("strategist", step("strategist", strategist))
    graph.add_node("copywriter", step("copywriter", copywriter))
    graph.add_node("visual_director", step("visual director", visual_director))
    graph.add_node("compliance_auditor", step("compliance auditor", compliance))
    graph.add_node("project_manager", step("project manager", project_manager))
    graph.set_entry_point("strategist")
    graph.add_edge("strategist", "copywriter")
    graph.add_edge("copywriter", "visual_director")
    graph.add_edge("visual_director", "compliance_auditor")
    graph.add_conditional_edges(
        "compliance_auditor",
        after_audit,
        {"retry": "copywriter", "plan": "project_manager", "done": END},
    )
    graph.add_edge("project_manager", END)
    return graph.compile()
