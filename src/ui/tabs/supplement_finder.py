"""Supplement Finder tab: a need in, NIH's own words and checked products out."""

from __future__ import annotations

import html
import logging

import gradio as gr

from src.supplements import finder
from src.supplements.models import get_inventory

logger = logging.getLogger(__name__)
LABELS = {
    "nutrient": "Nutrient",
    "some": "Some evidence",
    "unclear": "Unclear",
    "not_shown": "Not shown to help",
}


def _offer(o: finder.Offer) -> str:
    """One product. All text comes from outside, so it is escaped."""
    e = html.escape
    asks = ", ".join(o.ask_first_if)
    parts = [
        f'<img src="{e(o.image_url)}" alt="" loading="lazy" referrerpolicy="no-referrer" '
        'style="width:88px;height:88px;object-fit:contain;flex:none">',
        '<div style="min-width:0">',
        f"<strong>{e(o.title)}</strong><br>{e(o.price)} on {e(o.price_date)}, {e(o.size)}<br>",
        f"Contains: {e(', '.join(o.contains))}<br>",
        f"<strong>Ask first if the person:</strong> {e(asks)}<br>" if asks else "",
        f"<strong>Label warning:</strong> {e(o.label_warning[:300])}<br>"
        if o.label_warning
        else "",
        f'<a href="{e(o.product_url)}" target="_blank" rel="noopener">Store page</a> &nbsp; '
        f'<a href="{e(o.label_url)}" target="_blank" rel="noopener">NIH label record</a></div>',
    ]
    return f'<div style="display:flex;gap:14px;padding:12px 0">{"".join(parts)}</div>'


def show(question: str, about: str) -> tuple[str, str]:
    """The finding as Markdown and the products as HTML."""
    if not question.strip():
        return "Type what you need help with.", ""
    try:
        f = finder.find(question, about)
    except Exception:
        logger.exception("The supplement finder failed")
        return "Something went wrong. Please try again.", ""
    lines = [f.text]
    if f.ask:
        lines.append(f"**{f.ask}**")
    if f.sources:
        lines += ["#### What NIH says"]
        lines += [
            f"{s.number}. **{s.name}** for {s.purpose.lower()} ({LABELS[s.evidence]}): "
            f'"{s.quote}" [Source]({s.url})'
            for s in f.sources
        ]
    if f.held:
        lines += ["#### Held back"]
        lines += [f'- **{h.name}**. {h.why} "{h.quote}" [Source]({h.url})' for h in f.held]
    lines.append(f"_{f.notice}_")
    offers = "".join(_offer(o) for o in f.offers)
    if offers:
        offers = f"<h4>Products that contain these ingredients</h4>{offers}"
    return "\n\n".join(lines), offers


def build_supplement_finder_tab() -> None:
    stock = get_inventory()
    gr.Markdown(
        f"Search {len(stock.products):,} supplements by what they are for. NIH pages are the only "
        "source of uses and risks. These items are separate from the HealthSpring catalog and are "
        "not covered by its benefit."
    )
    with gr.Row():
        need = gr.Textbox(label="What do you need?", placeholder="trouble sleeping", scale=3)
        about = gr.Textbox(
            label="Medicines, conditions and allergies",
            placeholder="warfarin, allergic to shellfish",
            scale=3,
        )
    go = gr.Button("Find supplements", variant="primary")
    answer, offers = gr.Markdown(), gr.HTML()
    for event in (go.click, need.submit, about.submit):
        event(show, [need, about], [answer, offers])
