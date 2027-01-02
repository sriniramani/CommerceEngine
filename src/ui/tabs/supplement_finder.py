"""Supplement Finder tab: a need in, NIH's own words and checked products out."""

from __future__ import annotations

import html
import logging
import re

import gradio as gr

from src import basket
from src.products import get_products
from src.supplements import finder, nutrition_rag, plans
from src.supplements.graph import get_graph
from src.supplements.graph_rag import Answer, ask
from src.supplements.graph_view import draw
from src.supplements.market import get_market
from src.supplements.models import get_inventory
from src.supplements.nutrition import DIETS, get_nutrition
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
    lines = _official(a)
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


def _official(a: Answer) -> list[str]:
    """Quotes from NIH and USDA pages, then pages to read."""
    parts = []
    if a.official:
        rows = [
            f'- "{s.text}" {_link(f"{s.source}: {s.title}", s.url)}'
            + (f", reviewed {s.reviewed}" if s.reviewed else "")
            for s in a.official
        ]
        parts.append("#### What official pages say\n\n" + "\n".join(rows))
    if a.further:
        rows = [f"- {_link(s.title, s.url)}" for s in a.further]
        parts.append("#### Read more\n\n" + "\n".join(rows))
    return parts


def _table(head: str, rows: list[str]) -> str:
    return f"{head}\n|{'---|' * (head.count('|') - 1)}\n" + "\n".join(rows)


def read_book(question: str, about: str) -> tuple[str, str, str]:
    """An answer from the textbook: the text, the picture and products, then pages and amounts."""
    if not question.strip():
        return "Type a question.", "", ""
    try:
        a = nutrition_rag.ask(question, about)
    except Exception:
        logger.exception("The nutrition graph failed")
        return "Something went wrong. Please try again.", "", ""
    parts = []
    if a.amounts:
        rows = [f"| {t.who} | {t.amount} | {t.basis} | [{t.source}]({t.url}) |" for t in a.amounts]
        parts.append(_table("| Who | A day | Basis | Source |", rows))
    if a.foods:
        rows = [f"| {f.food} | {f.serving} | {f.amount} | {f.nutrient} | {f.page} |"
                for f in a.foods]  # fmt: skip
        parts.append(_table("| Food | Serving | Amount | Nutrient | Page |", rows))
    if a.quotes:
        parts.append("#### In the book's words")
        parts.append("\n".join(f'{q.number}. "{q.text}" Page {q.page}.' for q in a.quotes))
    parts += _official(a)
    if a.seen:
        parts.append(
            "\n".join(f"- Seen for sale: {_link(s.name, s.url)} {s.price}" for s in a.seen)
        )
    if a.paths:
        paths = "\n".join(f"- {p}" for p in dict.fromkeys(a.paths))
        parts.append(f"#### Links walked\n\n{paths}")
    if a.steps:
        parts.append(f"#### Steps\n\n{' → '.join(a.steps)}")
    parts.append(f"_{a.notice}_")
    offers = "".join(_offer(o) for o in a.offers)
    if offers:
        offers = f"<h4>Products that contain it</h4>{offers}"
    return a.text.replace("\n", "\n\n"), draw(a) + offers, "\n\n".join(parts)


def build_plan(
    age: float | None, sex: str, diet: str, goals: list[str], budget: float | None, about: str
) -> str:
    """A nutrition plan as Markdown."""
    if age is None or not 19 <= age <= 120:
        return "Plans are for adults of 19 to 120. Type an age."
    try:
        request = plans.PlanRequest(
            age=int(age), sex=sex, diet=diet, goals=goals or [], about_me=(about or "")[:500],
            monthly_budget=min(budget, 1000) if budget else None,
        )  # fmt: skip
        return plans.as_markdown(plans.make(request))
    except Exception:
        logger.exception("The nutrition plan failed")
        return "Something went wrong. Please try again."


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
    with gr.Accordion("Ask the nutrition textbook", open=False):
        book = get_nutrition()
        have = book.size()
        gr.Markdown(
            f"{have['facts']} checked facts, {have['food_amounts']} food amounts and "
            f"{have['passages']:,} passages from [{book.about['title']}]({book.about['url']}). "
            "Every answer names its page."
        )
        query = gr.Textbox(label="Question", placeholder="What should vegans watch for?")
        look = gr.Button("Ask the textbook")
        said, drawn, pages = gr.Markdown(), gr.HTML(), gr.Markdown()
        for event in (look.click, query.submit):
            event(read_book, [query, about], [said, drawn, pages])
    with gr.Accordion("Build a nutrition plan", open=False):
        gr.Markdown("For adults. Food comes first. Health details come from above.")
        with gr.Row():
            age = gr.Number(label="Age", value=40, minimum=19, maximum=120, precision=0)
            sex = gr.Radio(["woman", "man"], label="Daily amounts for a", value="woman")
            diet = gr.Radio([*DIETS], label="Eats", value="everything")
        with gr.Row():
            names = [(g.name, k) for k, g in book.goals.items()]
            goals = gr.CheckboxGroup(names, label="Goals")
            budget = gr.Number(
                label="Supplement budget a month, in dollars (0 for no limit)", minimum=0
            )
        plan = gr.Button("Build the plan")
        planned = gr.Markdown()
        plan.click(build_plan, [age, sex, diet, goals, budget, about], planned)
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
