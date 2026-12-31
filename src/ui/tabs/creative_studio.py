"""Creative Studio tab: brief, agent results, preview, human review and publishing."""

from __future__ import annotations

import html
import logging
import tempfile

import gradio as gr
from pydantic import ValidationError

from src.catalog.store import Catalog
from src.services.studio import StudioError, StudioService
from src.studio import supplement_guide
from src.studio.schemas import CampaignBrief, CampaignStatus, Channel, StudioState

logger = logging.getLogger(__name__)

CHANNEL_LABELS = [
    ("Full catalog (web and print)", Channel.CATALOG.value),
    ("Email", Channel.EMAIL.value),
    ("Landing page", Channel.LANDING_PAGE.value),
    ("Direct mail", Channel.DIRECT_MAIL.value),
    ("Paid social", Channel.PAID_SOCIAL.value),
]
ENGINES = [
    ("Standard wording (no AI model needed)", "template"),
    ("Written by the AI model", "llm"),
]
STATUS_TEXT = {
    CampaignStatus.RUNNING: "Running",
    CampaignStatus.PENDING_REVIEW: "Passed the automatic checks. Waiting for a person to review.",
    CampaignStatus.ESCALATED: "Failed the automatic checks. A person needs to fix the brief.",
    CampaignStatus.APPROVED: "Approved. Ready to publish.",
    CampaignStatus.REJECTED: "Rejected by the reviewer.",
    CampaignStatus.FAILED: "Stopped by an error.",
}


def _report_md(state: StudioState) -> str:
    lines = [f"### {state.brief.name}", f"**{STATUS_TEXT[state.status]}**"]
    if state.report:
        audit = {
            "passed": "passed",
            "failed": "failed",
            "not_run": "not run (standard wording is checked by rules only)",
        }[state.report.semantic_audit]
        lines.append(
            f"Copy: **{state.report.copy_verdict}**. "
            f"Visuals: **{state.report.visuals_verdict}**. "
            f"Sources verified: {state.report.verified_citations}. Drafts: {state.attempt}. "
            f"Meaning check: {audit}."
        )
        lines += [
            f"- **{i.rule_id}** at `{i.location}`: {i.description} {i.suggested_fix}"
            for i in state.report.issues
        ]
    lines.append("\n**Agent log**")
    lines += [f"- {e.at:%H:%M:%S} {e.agent}: {e.detail}" for e in state.log]
    if state.timeline:
        lines += [
            "\n**Suggested timeline**\n",
            "| Task | Owner | Start | Due |",
            "|---|---|---|---|",
        ]
        lines += [
            f"| {m.task} | {m.owner} | {m.start:%b %d} | {m.due:%b %d} |" for m in state.timeline
        ]
    return "\n\n".join(lines[:3]) + "\n\n" + "\n".join(lines[3:])


def _guide(purpose: str, about: str):
    page = supplement_guide.make(purpose, about)
    if page.refused:
        return page.refused, ""
    note = f"{len(page.skus)} products. {supplement_guide.STATUS}"
    if page.problems:
        note += "\n\n" + "\n".join(f"- {p}" for p in page.problems)
    shown = html.escape(page.html, quote=True)
    return note, (
        f'<iframe title="Supplement guide" sandbox srcdoc="{shown}" '
        'style="width:100%;height:700px;border:1px solid #1F1646;background:#fff"></iframe>'
    )


def build_supplement_guide() -> None:
    with gr.Accordion("Supplement guide page", open=False):
        gr.Markdown("One page for one need: NIH's words first, then checked products.")
        with gr.Row():
            need = gr.Dropdown(supplement_guide.purposes(), label="Need", value="sleep")
            about = gr.Textbox(label="Medicines, conditions and allergies (optional)")
        make = gr.Button("Make the page")
        note, page = gr.Markdown(), gr.HTML()
        make.click(_guide, [need, about], [note, page])


def build_creative_studio_tab(tab, catalog: Catalog, config, engine, audit) -> None:
    """Build the tab inside an existing gr.Tab context."""
    service = StudioService(catalog, config, engine, audit)

    def _choices() -> list[tuple[str, str]]:
        return [(f"{name} ({status})", cid) for cid, name, status in service.list()]

    with gr.Row():
        with gr.Column(scale=2):
            gr.Markdown("### 1. Brief")
            name = gr.Textbox(label="Campaign name", value="2026 OTC catalog")
            channels = gr.CheckboxGroup(
                CHANNEL_LABELS, label="What to make", value=[c for _, c in CHANNEL_LABELS]
            )
            sections = gr.Dropdown(
                catalog.categories,
                label="Catalog sections to feature",
                value=["Cold & Flu", "Allergy"],
                multiselect=True,
            )
            items = gr.Textbox(
                label="Item numbers to feature (optional)",
                placeholder="1166, 2003. Leave empty to let the strategist choose.",
            )
            engine_choice = gr.Radio(ENGINES, label="Copy", value="template")
            run = gr.Button("Create campaign", variant="primary")
        with gr.Column(scale=3):
            gr.Markdown("### 2. Result")
            campaign = gr.Dropdown([], label="Campaign", interactive=True)
            report = gr.Markdown("_Create a campaign, or choose an earlier one._")

    build_supplement_guide()

    gr.Markdown("### 3. Preview")
    channel = gr.Radio(CHANNEL_LABELS, label="Piece", value=Channel.CATALOG.value)
    preview = gr.HTML()

    gr.Markdown("### 4. Review and publish")
    with gr.Row():
        reviewer = gr.Textbox(label="Reviewer name")
        material_id = gr.Textbox(
            label="CMS material ID for this piece",
            placeholder="Leave empty to mark it 'pending, not for distribution'",
        )
        note = gr.Textbox(label="Note (optional)")
    with gr.Row():
        approve = gr.Button("Approve", variant="primary")
        reject = gr.Button("Reject", variant="stop")
        publish = gr.Button("Publish bundle (ZIP)")
    bundle = gr.File(label="Published bundle")

    def _show(cid: str | None, piece: str):
        if not cid:
            return "_Create a campaign, or choose an earlier one._", ""
        state = service.get(cid).state
        made = [a.channel for a in state.assets]
        if piece not in made:
            return _report_md(state), "<p>This campaign does not include that piece.</p>"
        page = html.escape(service.preview(cid, Channel(piece)), quote=True)
        frame = (
            f'<iframe title="Preview" sandbox="allow-scripts" srcdoc="{page}" '
            'style="width:100%;height:700px;border:1px solid #1F1646;background:#fff"></iframe>'
        )
        return _report_md(state), frame

    def _run(name_, channels_, sections_, items_, engine_):
        try:
            brief = CampaignBrief(
                name=name_.strip(),
                plan_year=catalog.data.plan_year,
                channels=channels_,
                categories=sections_,
                item_numbers=items_.replace(",", " ").split(),
                copy_engine=engine_,
            )
            cid = service.run(brief).campaign_id
        except ValidationError as e:
            raise gr.Error("Enter a name, and choose at least one piece and one section.") from e
        except StudioError as e:
            raise gr.Error(str(e)) from e
        return gr.update(choices=_choices(), value=cid)

    def _review(cid, who, mid, text, decision: bool):
        if not cid:
            raise gr.Error("Choose a campaign first.")
        try:
            service.review(cid, who, decision, text, mid)
        except StudioError as e:
            raise gr.Error(str(e)) from e
        return gr.update(choices=_choices(), value=cid)

    def _publish(cid):
        if not cid:
            raise gr.Error("Choose a campaign first.")
        try:
            data = service.publish(cid)
        except StudioError as e:
            raise gr.Error(str(e)) from e
        with tempfile.NamedTemporaryFile(
            delete=False, suffix=".zip", prefix="healthspring_catalog_"
        ) as f:
            f.write(data)
        return f.name

    view = ([campaign, channel], [report, preview])
    run.click(_run, [name, channels, sections, items, engine_choice], campaign).success(
        _show, *view
    )
    campaign.input(_show, *view)
    campaign.input(lambda: None, None, bundle)
    channel.input(_show, *view)
    form = [campaign, reviewer, material_id, note]
    approve.click(lambda *a: _review(*a, True), form, campaign).success(_show, *view)
    reject.click(lambda *a: _review(*a, False), form, campaign).success(_show, *view)
    publish.click(_publish, campaign, bundle)
    tab.select(lambda cid: gr.update(choices=_choices(), value=cid), campaign, campaign)
