from unittest.mock import MagicMock, patch

from src.agents.qa_scoring import _format_input
from src.catalog.store import get_catalog
from src.database.connection import session_scope
from src.database.models import SalesOrder
from src.sales.agent import SalesAgent, SalesSession
from src.security.audit import AuditLogger
from src.services.history import get_call_detail
from src.services.sales import order_pdf, save_order, score_conversation, to_transcript
from tests.conftest import make_qa_scores, make_summary, make_transcription

CATALOG = get_catalog()
CONFIG = MagicMock(llm_provider="openai", llm_timeout_seconds=5)


def finished_chat() -> tuple[SalesAgent, SalesSession]:
    agent, session = SalesAgent(CATALOG), SalesSession()
    for text in ("add 1970 and 1253", "check out", "COMPLETE TRANSACTION"):
        agent.reply(session, text)
    return agent, session


def test_order_is_saved_once_with_a_pdf(db_engine):
    agent, session = finished_chat()
    total, audit = agent.cart_total(session), AuditLogger(engine=db_engine)
    save_order(session, total, db_engine, audit)
    save_order(session, total, db_engine, audit)
    with session_scope(db_engine) as db:
        rows = db.query(SalesOrder).all()
        assert [r.total_cents for r in rows] == [6525]
    assert order_pdf(session, total, CATALOG).startswith(b"%PDF")


@patch("src.services.sales.run_qa_scoring")
@patch("src.services.sales.run_summarization")
def test_scored_chat_appears_in_history(summarize, score, db_engine):
    _, session = finished_chat()
    summarize.return_value, score.return_value = make_summary(), make_qa_scores()
    out = score_conversation(session, CATALOG, CONFIG, db_engine, AuditLogger(engine=db_engine))
    assert "matches the catalog" in out
    detail = get_call_detail(db_engine, session.session_id)
    assert detail["status"] == "completed"
    assert detail["report"] is not None
    assert "Customer: add 1970" in detail["transcript"]


@patch("src.services.sales.run_summarization", side_effect=RuntimeError("no model"))
def test_chat_is_kept_when_the_model_is_down(_summarize, db_engine):
    _, session = finished_chat()
    out = score_conversation(session, CATALOG, CONFIG, db_engine, AuditLogger(engine=db_engine))
    assert "Not scored" in out
    assert get_call_detail(db_engine, session.session_id)["status"] == "failed"


def test_qa_prompt_gets_benefit_rules_only_for_otc_conversations():
    _, session = finished_chat()
    assert "BENEFIT RULES" in _format_input(to_transcript(session))
    assert "BENEFIT RULES" not in _format_input(make_transcription())
