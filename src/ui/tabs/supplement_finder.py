"""Supplement Finder tab: a need in, NIH's own words and checked products out."""

from __future__ import annotations

import html
import logging
import re

import gradio as gr

from src import basket
from src.products import get_products
from src.supplements import finder
from src.supplements.graph import get_graph
from src.supplements.graph_rag import ask
from src.supplements.graph_view import draw
from src.supplements.market import get_market
from src.supplements.models import get_inventory
from src.supplements.updates import get_updates

logger = logging.getLogger(__name__)
LABELS = {
    "nutrient": "Nutrient",
    "some": "Some evidence",
    "unclear": "Unclear",
    "not_shown": "Not shown to help",
}


def _link(text: str, url: str) -> str:
    """A Markdown link whose text cannot break out of the link."""
    clean = re.sub(r"[\[\]<>]", " ", text)
    return f"[{clean}]({url})"


def _offer(o: finder.Offer) -> str:
    """One product. All text comes from outside, so it is escaped."""
    e = html.escape
    asks = ", ".join(o.ask_first_if)
    parts = [
        f'<img src="{e(o.image_url)}" alt="" loading="lazy" referrerpolicy="no-referrer" '
        'style="width:88px;height:88px;object-fit:contain;flex:none">',
        '<div style="min-width:0">',
        f"<strong>{e(o.title)}</strong> ({e(o.sku)})<br>",
        f"{e(o.price)} on {e(o.price_date)}, {e(o.size)}<br>",
        f"Contains: {e(', '.join(o.contains))}<br>",
        f"<strong>Ask first if the person:</strong> {e(asks)}<br>" if asks else "",
        f"<strong>Label warning:</strong> {e(o.label_warning[:300])}<br>"
        if o.label_warning
        else "",
        "<strong>Label warning:</strong> none printed. That does not show it is safe for you. Ask "
        "a pharmacist.<br>"
        if o.no_warning_printed
        else "",
        f"<strong>California warning:</strong> {e(o.california_warning)}<br>"
        if o.california_warning
        else "",
        f"Store rating: {o.rating} of 5 from {o.reviews:,} reviews<br>" if o.rating else "",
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


def explore(question: str, about: str) -> tuple[str, str, str]:
    """A graph answer: the text, the picture of the links walked, and the sources."""
    if not question.strip():
        return "Type a question.", "", ""
    try:
        a = ask(question, about)
    except Exception:
        logger.exception("The supplement graph failed")
        return "Something went wrong. Please try again.", "", ""
    lines = []
    if a.studies:
        lines += ["#### Studies quoted"]
        lines += [
            f"{s.number}. {s.kind.capitalize()}, {s.year}, _{s.journal}_. "
            f"{_link(s.title, s.url)} {s.says}"
            for s in a.studies
        ]
    if a.held:
        lines += ["#### Held back or listed"]
        lines += [
            f"- **{h.name}**. {h.why}" + (f' "{h.quote}"' if h.quote else "")
            + f" [{h.source}]({h.url})" for h in a.held
        ]  # fmt: skip
    if a.paths:
        lines += ["#### Links walked", *(f"- {p}" for p in dict.fromkeys(a.paths))]
    if a.steps:
        lines += ["#### Steps", " → ".join(a.steps)]
    lines.append(f"_{a.notice}_")
    offers = "".join(_offer(o) for o in a.offers)
    if offers:
        offers = f"<h4>Products that contain these ingredients</h4>{offers}"
    return a.text.replace("\n", "\n\n"), draw(a) + offers, "\n".join(
        f"\n{x}\n" if not x.startswith("-") else x for x in lines
    )  # fmt: skip


VERDICTS = {
    "ok": "**These rules found nothing.** That is not a promise that they are safe together.",
    "ask": "**Ask a pharmacist before using these together.**",
    "stop": "**Don't use these together.**",
}


def together(numbers: str, about: str) -> str:
    """Several products checked as one basket, as Markdown."""
    skus = re.findall(r"\b(?:SUP-)?\d{4}\b", numbers.upper())
    if not skus:
        return "Type at least one number, such as SUP-0253 or 1879."
    try:
        found = basket.check(skus[:20], about)
    except KeyError as e:
        return f"{e.args[0]} is not in our lists."
    products = get_products()
    names = [f"{p.sku} {p.name}" for s in dict.fromkeys(skus[:20]) if (p := products.get(s))]
    lines = [f"Checked: {', '.join(names)}", VERDICTS[found.verdict]]
    for p in found.problems:
        lines.append(f"- {p.text}" + (f' "{p.quote}" [NIH]({p.url})' if p.quote else ""))
    if found.totals:
        rows = [
            f"| {t.nutrient} | {basket.in_units(t.mg)} | {basket.in_units(t.limit_mg)} |"
            for t in found.totals
        ]
        lines.append("| Nutrient | One serving of each | Adult daily limit |\n|---|---|---|\n"
                     + "\n".join(rows))  # fmt: skip
    if found.uncounted:
        lines.append(f"Amounts I couldn't read: {', '.join(found.uncounted)}.")
    lines.append(f"_{found.note}_")
    return "\n\n".join(lines)


def cheaper(sku: str) -> str:
    products = get_products()
    this = products.get(sku)
    if this is None:
        return "Type one product number, such as SUP-0253."
    rows, elsewhere = [this, *products.cheaper(sku)], _elsewhere(this.sku)
    if len(rows) == 1:
        none = f"I found nothing cheaper that matches {this.name} closely enough to compare."
        return f"{none}\n\n{elsewhere}".strip()
    head = "| Product | Contains | Price | Per serving |\n|---|---|---|---|\n"
    return (
        head
        + "\n".join(
            f"| {p.name} ({p.sku}) | {', '.join(p.contains)} | {p.price} | {p.per_serving} |"
            for p in rows
        )
        + (f"\n\n{elsewhere}" if elsewhere else "")
    )


def _elsewhere(sku: str) -> str:
    """What other stores showed for this exact item, with where and when it was read."""
    market = get_market()
    if not (seen := market.seen(sku)):
        return ""
    lines = [f"**The same item at other stores**, read {market.read_on}. Prices change."]
    lines += ["| Store | Price | Read from |\n|---|---|---|"]
    rows = [f"| [{s.seller}]({s.url}) | ${s.price_cents / 100:.2f} | {s.read_from} |" for s in seen]
    return f"{lines[0]}\n\n{lines[1]}\n" + "\n".join(rows)


def latest() -> str:
    """The newest FDA notices as Markdown."""
    updates = get_updates()
    if updates is None:
        return "Not collected yet. See docs/supplements.md."

    lines = [f"Read from fda.gov on {updates.read_on}. A product missing here is not proven safe."]
    lines += ["#### Hidden drugs found"]
    lines += [f"- {n.date}: {_link(n.title, n.url)}" for n in updates.warnings[:8]]
    lines += ["#### Recalls"]
    for r in updates.recalls[:8]:
        reason = re.sub(r"[<>]", " ", r.reason)
        lines.append(f"- {r.date}: {_link(f'{r.brand}, {r.product}', r.url)}. {reason}")
    lines += ["#### FDA news"]
    lines += [f"- {n.date}: {_link(n.title, n.url)}" for n in updates.news]
    return "\n".join(line if line.startswith("-") else f"\n{line}\n" for line in lines)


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
    with gr.Accordion("Ask the evidence graph", open=False):
        size = get_graph().size()
        gr.Markdown(
            f"{size['links']:,} links join {size['ingredients']} ingredients to needs, medicines, "
            f"side effects, {size['studies']:,} published studies and our products. Health details "
            "come from above."
        )
        asked = gr.Textbox(
            label="Question", placeholder="What supplements interact with blood thinners?"
        )
        walk = gr.Button("Ask the graph")
        found, picture, sources = gr.Markdown(), gr.HTML(), gr.Markdown()
        for event in (walk.click, asked.submit):
            event(explore, [asked, about], [found, picture, sources])
    with gr.Accordion("Check products together", open=False):
        gr.Markdown("SUP- numbers or HealthSpring item numbers. Health details come from above.")
        numbers = gr.Textbox(label="Product numbers", placeholder="SUP-0253, 1879")
        check = gr.Button("Check together")
        result = gr.Markdown()
        for event in (check.click, numbers.submit):
            event(together, [numbers, about], result)
    with gr.Accordion("Find the same thing for less", open=False):
        sku = gr.Textbox(label="Product number", placeholder="SUP-0003")
        compare = gr.Button("Compare")
        table = gr.Markdown()
        for event in (compare.click, sku.submit):
            event(cheaper, sku, table)
    with gr.Accordion("Latest FDA recalls and warnings", open=False):
        gr.Markdown(latest())
    for event in (go.click, need.submit, about.submit):
        event(show, [need, about], [answer, offers])
