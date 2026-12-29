"""Saves finished sales conversations and runs the existing QA pipeline on them."""

from __future__ import annotations

import json
import logging
import re
import uuid
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from src.agents.qa_scoring import run_qa_scoring
from src.agents.report import compile_report
from src.agents.summarization import run_summarization
from src.catalog.models import format_cents
from src.catalog.store import CartTotal, Catalog
from src.database.connection import session_scope
from src.database.models import CallRecord, SalesOrder
from src.graph.state import (
    AudioProperties,
    IntakeResult,
    PIIScanResult,
    TranscriptionResult,
    TranscriptionSegment,
)
from src.safety.qa import evaluate, to_markdown
from src.safety.registry import get_registry
from src.sales.agent import SalesSession
from src.sales.grounding import price_errors
from src.security.audit import AuditLogger
from src.utils.config import Config
from src.utils.formatters import format_qa

logger = logging.getLogger(__name__)


def _plain(markdown: str) -> str:
    return re.sub(r"\s*\n\s*", " ", re.sub(r"[*\\]+", "", markdown)).strip()


def to_transcript(session: SalesSession) -> TranscriptionResult:
    """Express a chat in the same shape as a transcribed call."""
    start = session.messages[0].at if session.messages else None
    segments = []
    for m in session.messages:
        at = (m.at - start).total_seconds() if start else 0.0
        segments.append(
            TranscriptionSegment(
                text=_plain(m.text),
                start_time=at,
                end_time=at,
                speaker="Agent" if m.role == "agent" else "Customer",
                confidence=1.0,
                low_confidence=False,
            )
        )
    return TranscriptionResult(
        call_id=uuid.UUID(session.session_id),
        full_text="\n".join(f"{s.speaker}: {s.text}" for s in segments),
        segments=segments,
        overall_confidence=1.0,
        flagged_for_review=False,
    )


def save_order(session: SalesSession, total: CartTotal, engine, audit: AuditLogger) -> None:
    """Store a completed order list. Saving the same session twice has no effect."""
    with session_scope(engine) as db:
        if db.query(SalesOrder).filter_by(session_id=session.session_id).count():
            return
        db.add(
            SalesOrder(
                session_id=session.session_id,
                items_json=json.dumps(session.cart),
                total_cents=total.subtotal_cents,
            )
        )
    audit.log(
        call_id=session.session_id,
        action="order_list_completed",
        user="sales_agent",
        details={"items": len(total.lines), "total": format_cents(total.subtotal_cents)},
    )


def score_conversation(
    session: SalesSession, catalog: Catalog, config: Config, engine, audit: AuditLogger
) -> str:
    """Run summary and QA on a chat, save it to call history and return markdown.

    The price check needs no language model, so it is reported even if scoring fails.
    """
    if not any(m.role == "member" for m in session.messages):
        return "There is no conversation to score yet."
    transcript = to_transcript(session)
    agent_text = "\n".join(m.text for m in session.messages if m.role == "agent")
    errors = price_errors(agent_text.replace("*", ""), catalog)
    check = (
        "### Price check\n" + "\n".join(f"- {e}" for e in errors)
        if errors
        else "### Price check\nEvery item and price the assistant quoted matches the catalog."
    )

    metrics = evaluate(session, get_registry(catalog))
    check += f"\n\n{to_markdown(metrics)}"

    report, problem = None, ""
    try:
        options = {
            "max_retries": 1,
            "timeout": config.llm_timeout_seconds,
            "provider": config.llm_provider,
        }
        summary = run_summarization(transcript, **options)
        scores = run_qa_scoring(transcript, summary, **options)
        intake = IntakeResult(
            call_id=transcript.call_id,
            audio_path="",
            audio_properties=AudioProperties(
                duration_seconds=transcript.segments[-1].end_time,
                sample_rate=0,
                channels=0,
                format="chat",
                file_size_bytes=0,
            ),
            pii_scan=PIIScanResult(pii_detected=False, redacted_fields=[]),
            validation_passed=True,
            validation_error=None,
        )
        critical = any(f.severity == "critical" for f in scores.compliance_flags)
        status = "flagged_for_review" if critical or errors else "completed"
        report = compile_report(intake, transcript, summary, scores, trace_id="", status=status)
    except Exception as e:
        logger.exception("score_conversation: language model scoring failed")
        problem = str(e)

    with session_scope(engine) as db:
        row = db.query(CallRecord).filter_by(call_id=session.session_id).one_or_none()
        if row is None:
            row = CallRecord(call_id=session.session_id, audio_filename="Sales chat")
            db.add(row)
        row.status = report.status if report else "failed"
        row.transcript_text = transcript.full_text
        if report:
            row.summary_json = report.summary.model_dump_json()
            row.qa_scores_json = report.qa_scores.model_dump_json()
            row.report_json = report.model_dump_json()
    audit.log(
        call_id=session.session_id,
        action="chat_scored" if report else "chat_scoring_failed",
        user="sales_agent",
        details={
            "price_errors": len(errors),
            "escalated": session.escalated,
            "metrics": metrics.model_dump(),
        },
    )
    if report is None:
        return (
            f"{check}\n\n### AI quality score\nNot scored: the language model did not answer. The "
            f"conversation is saved in the history tab.\n\n```\n{problem[:300]}\n```"
        )
    return f"{check}\n\n{format_qa(report.qa_scores.model_dump())}"


def order_pdf(session: SalesSession, total: CartTotal, catalog: Catalog) -> bytes:
    """Printable order list laid out like the booklet's order form."""
    d = catalog.data
    styles = getSampleStyleSheet()
    body = styles["BodyText"]
    rows: list[list] = [["Item #", "Product", "Qty", "Unit price", "Total"]]
    for ln in total.lines:
        p = ln.product
        marks = ("*" if p.part_b_d else "") + ("(DP)" if p.dual_purpose else "")
        name = Paragraph(escape(p.label.replace("”", '"')) + marks, body)
        rows.append([p.item_number, name, ln.quantity, p.price, format_cents(ln.total_cents)])
    rows.append(["", "Total before tax", "", "", format_cents(total.subtotal_cents)])
    table = Table(rows, colWidths=[50, 290, 35, 65, 65], repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F1646")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("LINEBELOW", (0, 0), (-1, -1), 0.5, colors.HexColor("#1F1646")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
                ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
            ]
        )
    )
    story: list = [
        Paragraph(f"{d.brand} {d.plan_year} OTC order list", styles["Title"]),
        Paragraph("<b>This list has not been submitted.</b> To place your order:", body),
        Paragraph(f"Online: {d.website}", body),
        Paragraph(f"Phone: {d.phone} (TTY {d.tty}), {d.hours}", body),
        Paragraph(f"Mail: {d.mail_address}", body),
        Spacer(1, 12),
        table,
        Spacer(1, 12),
    ]
    if any(ln.product.part_b_d for ln in total.lines):
        story.append(Paragraph("* " + escape(catalog.fact("fact:part_b_d").quote), body))
    if any(ln.product.dual_purpose for ln in total.lines):
        story.append(Paragraph("(DP) " + escape(catalog.fact("fact:dual_purpose").quote), body))
    story.append(Paragraph(escape(catalog.fact("fact:returns").quote), body))
    buf = BytesIO()
    SimpleDocTemplate(buf, pagesize=letter, title=f"{d.brand} OTC order list").build(story)
    return buf.getvalue()
