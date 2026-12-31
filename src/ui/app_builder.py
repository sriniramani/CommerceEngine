"""Gradio app builder — assembles all tabs into the main UI."""

from __future__ import annotations

import gradio as gr

from src.catalog.store import get_catalog
from src.services.observability import get_observability_dashboard
from src.ui.tabs.analyze import build_analyze_tab
from src.ui.tabs.creative_studio import build_creative_studio_tab
from src.ui.tabs.history import build_history_tab, wire_history_autoload
from src.ui.tabs.observability import (
    build_observability_tab,
    wire_observability_autoload,
)
from src.ui.tabs.sales_assistant import build_sales_assistant_tab
from src.ui.tabs.simulation import build_simulation_tab
from src.ui.tabs.supplement_finder import build_supplement_finder_tab


def build_app(config, workflow, engine, audit) -> gr.Blocks:
    """Build the complete Gradio application."""
    catalog = get_catalog()
    with gr.Blocks(
        title="CommerceEngine",
        theme=gr.themes.Soft(),
    ) as ui:
        gr.Markdown(
            "# CommerceEngine\n\n"
            "The staff app. Upload call recordings to "
            "generate transcripts, summaries, quality scores, and compliance reports. "
            f"Help members shop the {catalog.data.brand} {catalog.data.plan_year} OTC catalog, "
            "publish it from the Creative Studio, find supplements, and run a simulated day."
        )

        with gr.Tab("Analyze Call"):
            build_analyze_tab(workflow, engine, audit)

        with gr.Tab("Sales Assistant"):
            build_sales_assistant_tab(catalog, config, engine, audit)

        with gr.Tab("Supplement Finder"):
            build_supplement_finder_tab()

        with gr.Tab("Creative Studio") as studio_tab:
            build_creative_studio_tab(studio_tab, catalog, config, engine, audit)

        with gr.Tab("Simulated Day"):
            build_simulation_tab()

        with gr.Tab("All MP3 History") as history_tab:
            history_table, call_ids_state = build_history_tab(engine)
            wire_history_autoload(history_tab, history_table, call_ids_state, engine)

        with gr.Tab("Observability") as obs_tab:
            obs_metrics, obs_langsmith, obs_audit = build_observability_tab(
                engine, config.langchain_project
            )
            wire_observability_autoload(
                obs_tab,
                obs_metrics,
                obs_langsmith,
                obs_audit,
                engine,
                config.langchain_project,
            )

        ui.load(
            fn=lambda: get_observability_dashboard(engine, config.langchain_project),
            outputs=[obs_metrics, obs_langsmith, obs_audit],
        )

    return ui
