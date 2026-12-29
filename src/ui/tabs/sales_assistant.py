"""Sales Assistant tab: chat, live cart and order list."""

from __future__ import annotations

import logging
import tempfile

import gradio as gr

from src.catalog.models import format_cents
from src.catalog.store import Catalog
from src.safety import faa
from src.sales.agent import SalesAgent, SalesSession
from src.sales.understanding import understand_with_llm
from src.services.sales import order_pdf, save_order, score_conversation
from src.studio.care_card import card_pdf, create_card

logger = logging.getLogger(__name__)

EXAMPLES = [
    "Something for a stuffy nose under $15",
    "My allowance is $75",
    "Do unused dollars roll over?",
    "What helps with heartburn, no Part B or D items",
    "I'm a pilot and allergic to aspirin. What can I take for a runny nose?",
    "Can I take Advil with Aleve?",
]


def _cart_rows(agent: SalesAgent, session: SalesSession) -> list[list[str]]:
    return [
        [
            ln.product.item_number,
            ln.product.name
            + ("*" if ln.product.part_b_d else "")
            + (" ‡" if ln.product.dual_purpose else ""),
            str(ln.quantity),
            format_cents(ln.total_cents),
        ]
        for ln in agent.cart_total(session).lines
    ]


def _cart_summary(agent: SalesAgent, session: SalesSession) -> str:
    total = agent.cart_total(session)
    lines = [f"**Total before tax:** {format_cents(total.subtotal_cents)}"]
    if total.remaining_cents is not None and total.allowance_cents is not None:
        lines.append(f"**Allowance you told me:** {format_cents(total.allowance_cents)}")
        if total.remaining_cents < 0:
            lines.append(f"**Over by:** {format_cents(-total.remaining_cents)}")
        else:
            lines.append(f"**Left this quarter:** {format_cents(total.remaining_cents)}")
    return "\n\n".join(lines)


def _safety_panel(agent: SalesAgent, session: SalesSession) -> str:
    """What the member told us and where the checks stand."""
    p = session.profile

    def told(values: list[str] | None, extra: list[str]) -> str:
        if values is None and not extra:
            return "not asked yet"
        return ", ".join([*(values or []), *extra]) or "none"

    plan = "Aetna Better Health" if p.plan == "Aetna_Better_Health_OTC" else "HealthSpring"
    lines = [
        f"**Allergies:** {told(p.allergies, [c.upper() for c in p.allergy_classes])}",
        f"**Medicines taken:** {told(p.medications, p.unrecognized_medications)}",
        f"**Plan checked:** {plan}",
    ]
    if p.is_pilot:
        status = faa.check_items(session.cart, p, agent.registry).faa_status
        shown = {"NO_GO": "⛔ DO NOT FLY", "CONDITIONAL_GROUND_TRIAL": "Ground trial first"}
        lines.append(f"**Flying:** {shown.get(status, 'GO' if status == 'GO' else 'no medicine')}")
    if session.held:
        lines.append(f"**Waiting for approval:** item {', '.join(session.held)}")
    return "\n\n".join(lines)


def _temp_file(content: bytes, prefix: str) -> str:
    with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf", prefix=prefix) as f:
        f.write(content)
    return f.name


def build_sales_assistant_tab(catalog: Catalog, config, engine, audit) -> None:
    """Build the tab inside an existing gr.Tab context."""
    agent = SalesAgent(catalog, fallback=lambda t: understand_with_llm(t, config.llm_provider))
    opening = [{"role": "assistant", "content": agent.greeting()}]
    session_state = gr.State(value=SalesSession)

    with gr.Row():
        with gr.Column(scale=3):
            chat = gr.Chatbot(value=opening, type="messages", height=520, label="Conversation")
            box = gr.Textbox(
                label="Your message", placeholder="Type a need, an item number or a question"
            )
            with gr.Row():
                send = gr.Button("Send", variant="primary")
                restart = gr.Button("New conversation", variant="secondary")
            gr.Examples(EXAMPLES, inputs=box)
        with gr.Column(scale=2):
            gr.Markdown("### Cart")
            cart = gr.Dataframe(
                headers=["Item #", "Product", "Qty", "Total"],
                column_widths=["17%", "49%", "12%", "22%"],
                interactive=False,
                wrap=True,
            )
            totals = gr.Markdown("**Total before tax:** $0.00")
            gr.Markdown("### Safety check")
            safety = gr.Markdown(_safety_panel(agent, SalesSession()))
            order_file = gr.File(label="Order list and care card (PDF)", visible=False)
            gr.Markdown("### Conversation quality")
            score = gr.Button("Score and save to history", variant="secondary")
            score_out = gr.Markdown()
    card_out = gr.HTML(visible=False)

    def _respond(text: str, history: list, session: SalesSession):
        if not text.strip():
            return "", history, session, *[gr.skip()] * 5
        was_open = session.status != "completed"
        answer = agent.reply(session, text)
        # Show the redacted copy, so private details don't stay on screen.
        shown = session.messages[-2].text
        history = [
            *history,
            {"role": "user", "content": shown},
            {"role": "assistant", "content": answer},
        ]
        file_update = card_update = gr.skip()
        if was_open and session.status == "completed":
            total = agent.cart_total(session)
            save_order(session, total, engine, audit)
            files = [_temp_file(order_pdf(session, total, catalog), "healthspring_order_list_")]
            made = create_card(
                session.cart, session.profile, agent.registry, session.allowance_cents
            )
            if made.verdict.status == "APPROVED":
                files.append(_temp_file(card_pdf(made.card), "healthspring_care_card_"))
                card_update = gr.update(value=made.html, visible=True)
            else:
                logger.error(f"Care card not shown: {made.verdict.revision_notes}")
            file_update = gr.update(value=files, visible=True)
        rows, summary = _cart_rows(agent, session), _cart_summary(agent, session)
        panel = _safety_panel(agent, session)
        return "", history, session, rows, summary, file_update, panel, card_update

    def _restart():
        session = SalesSession()
        hidden = gr.update(value=None, visible=False)
        summary, panel = _cart_summary(agent, session), _safety_panel(agent, session)
        return opening, session, [], summary, hidden, "", panel, hidden

    outputs = [box, chat, session_state, cart, totals, order_file, safety, card_out]
    send.click(_respond, [box, chat, session_state], outputs)
    box.submit(_respond, [box, chat, session_state], outputs)
    restart.click(
        _restart,
        None,
        [chat, session_state, cart, totals, order_file, score_out, safety, card_out],
    )
    score.click(
        lambda: "Scoring the conversation. This can take a few minutes.", None, score_out
    ).then(
        lambda session: score_conversation(session, catalog, config, engine, audit),
        session_state,
        score_out,
    )
