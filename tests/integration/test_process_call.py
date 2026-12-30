"""process_call must record every outcome, not only successful calls."""

import uuid
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from src.agents.report import compile_report
from src.database.connection import session_scope
from src.database.models import AuditLogEntry, CallRecord
from src.graph.state import ComplianceFlag
from src.graph.workflow import supervisor_review_node
from src.security.audit import AuditLogger
from src.services.observability import get_observability_dashboard
from src.services.pipeline import process_call
from src.utils import llm_factory
from tests.conftest import (
    make_intake_result,
    make_qa_scores,
    make_summary,
    make_transcription,
    make_wav_bytes,
)

pytestmark = pytest.mark.integration


@pytest.fixture
def audio(tmp_path):
    path = tmp_path / "call.wav"
    path.write_bytes(make_wav_bytes())
    return str(path)


def _run(audio, engine, **invoke):
    workflow = MagicMock()
    workflow.invoke.configure_mock(**invoke)
    return process_call(audio, None, None, workflow, engine, AuditLogger(engine=engine))


def _state(engine):
    with session_scope(engine) as s:
        records = [r.status for r in s.query(CallRecord).all()]
        actions = [a.action for a in s.query(AuditLogEntry).order_by(AuditLogEntry.id).all()]
    return records, actions


def test_failed_call_is_recorded(audio, db_engine):
    result = _run(audio, db_engine, return_value={"status": "failed", "error": "bad"})
    assert not result.success
    assert _state(db_engine) == (["failed"], ["started", "failed"])


def test_exception_is_recorded(audio, db_engine):
    result = _run(audio, db_engine, side_effect=RuntimeError("boom"))
    assert "boom" in result.error
    assert _state(db_engine) == (["failed"], ["started", "failed"])


def test_critical_call_is_flagged_and_counted(audio, db_engine):
    qa = make_qa_scores()
    qa.compliance_flags = [
        ComplianceFlag(violation="No ID check", severity="critical", transcript_reference="00:02")
    ]
    state = {
        "intake": make_intake_result(audio_path=""),
        "transcription": make_transcription(),
        "summary": make_summary(),
        "qa_scores": qa,
    }
    result = _run(audio, db_engine, return_value={**state, **supervisor_review_node(state)})
    assert result.success
    assert _state(db_engine) == (["flagged_for_review"], ["started", "flagged"])
    metrics, _, _ = get_observability_dashboard(db_engine, "p")
    assert "Flagged for Review | **1**" in metrics
    assert "Total Compliance Flags | **1**" in metrics


def test_non_ascii_and_markup_survive_report_export(audio, db_engine):
    summary = make_summary()
    summary.sentiment_trajectory = "Frustrated → Satisfied"
    summary.call_purpose = "Wants a refund <b & more"
    report = compile_report(
        make_intake_result(audio_path="", call_id=uuid.uuid4()),
        make_transcription(),
        summary,
        make_qa_scores(),
        "",
    )
    result = _run(audio, db_engine, return_value={"report": report, "status": "completed"})
    assert result.success
    assert "→" in Path(result.json_path).read_text(encoding="utf-8")
    assert Path(result.pdf_path).read_bytes().startswith(b"%PDF")


def test_model_name_comes_from_environment(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    monkeypatch.setenv("LLM_MODEL", "custom-model")
    assert llm_factory.get_llm("openai").model_name == "custom-model"


def test_calls_are_traced_and_shown_on_the_dashboard(audio, db_engine):
    from src.services.evaluation import evaluator_for

    report = compile_report(
        make_intake_result(audio_path=""), make_transcription(), make_summary(), make_qa_scores(),
        "",
    )  # fmt: skip
    _run(audio, db_engine, return_value={"report": report, "status": "completed"})
    _run(audio, db_engine, side_effect=RuntimeError("boom"))
    evaluator = evaluator_for(db_engine)
    evaluator.drain()
    # The stand-in workflow ran none of the steps, so the checks must notice that.
    reasons = str(evaluator.summary()["queue"])
    assert "never called: intake" in reasons and "boom" in reasons
    metrics, _, _ = get_observability_dashboard(db_engine, "p")
    assert "Calls to review: 2" in metrics
