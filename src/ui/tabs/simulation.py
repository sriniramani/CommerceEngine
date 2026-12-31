"""Simulated Day tab: shoppers with habits, surprises, and a referee over the real modules."""

from __future__ import annotations

import html

import gradio as gr

from src.simulation.day import run
from src.simulation.report import render


def play(seed: float | None, shoppers: float) -> str:
    page = html.escape(render(run(int(seed or 0), int(shoppers))), quote=True)
    return (
        f'<iframe title="The simulated day" sandbox="allow-scripts" srcdoc="{page}" '
        'style="width:100%;height:820px;border:1px solid #1F1646;background:#fff"></iframe>'
    )


def build_simulation_tab() -> None:
    gr.Markdown(
        "One simulated day. Shoppers with different habits talk to the real modules while a "
        "recall, a flash sale and a stock-out happen around them. A referee then checks the "
        "records. **Every shopper, order and event is simulated.**"
    )
    with gr.Row():
        seed = gr.Number(label="Seed (one number, one day)", value=7, precision=0, minimum=0)
        shoppers = gr.Slider(17, 150, value=60, step=1, label="Shoppers")
    start = gr.Button("Run the day", variant="primary")
    start.click(play, [seed, shoppers], gr.HTML())
