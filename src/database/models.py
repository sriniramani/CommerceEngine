from __future__ import annotations

from datetime import datetime

from sqlalchemy import Column, DateTime, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


class CallRecord(Base):
    __tablename__ = "call_records"

    id = Column(Integer, primary_key=True, autoincrement=True)
    call_id = Column(String(36), unique=True, nullable=False, index=True)
    status = Column(String(20), nullable=False)
    audio_filename = Column(String(255), nullable=False)
    transcript_text = Column(Text, nullable=True)
    summary_json = Column(Text, nullable=True)
    qa_scores_json = Column(Text, nullable=True)
    report_json = Column(Text, nullable=True)
    processed_at = Column(DateTime, nullable=False, default=datetime.now)
    trace_id = Column(String(255), nullable=True)


class AuditLogEntry(Base):
    __tablename__ = "audit_log"

    id = Column(Integer, primary_key=True, autoincrement=True)
    call_id = Column(String(36), nullable=False, index=True)
    action = Column(String(100), nullable=False)
    user = Column(String(100), nullable=False)
    timestamp = Column(DateTime, nullable=False, default=datetime.now)
    details = Column(Text, nullable=True)


class TranscriptionCache(Base):
    __tablename__ = "transcription_cache"

    id = Column(Integer, primary_key=True, autoincrement=True)
    audio_hash = Column(String(64), unique=True, nullable=False, index=True)
    transcription_json = Column(Text, nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.now)


class SalesOrder(Base):
    """An order list finished in the Sales Assistant (not a submitted order)."""

    __tablename__ = "sales_orders"

    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(String(36), unique=True, nullable=False, index=True)
    items_json = Column(Text, nullable=False)
    total_cents = Column(Integer, nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.now)


class Campaign(Base):
    """A Creative Studio run. ``state_json`` is saved after every agent step."""

    __tablename__ = "campaigns"

    id = Column(Integer, primary_key=True, autoincrement=True)
    campaign_id = Column(String(36), unique=True, nullable=False, index=True)
    name = Column(String(255), nullable=False)
    status = Column(String(40), nullable=False)
    state_json = Column(Text, nullable=False)
    content_sha256 = Column(String(64), nullable=True)
    reviewer = Column(String(100), nullable=True)
    review_note = Column(Text, nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
    material_id = Column(String(60), nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.now)
