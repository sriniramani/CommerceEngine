"""The tables. SQLite by default, PostgreSQL with AEO_DATABASE_URL.

``migrate`` creates what is missing. It records whether the database holds a demo or live run and
refuses to open it as the other kind, so simulated numbers can't mix with measured ones.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import JSON, ForeignKey, String, Text, create_engine, event, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from shared.config import DATA, Settings, SettingsError

SCHEMA_VERSION = "1"


_ago = timedelta(0)


def now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None) - _ago


def pretend(ago: timedelta) -> None:
    """Date new entries in the past. Only ``shared.story`` uses this, and only for the demo."""
    global _ago
    _ago = ago


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: JSON, list[Any]: JSON, dict[str, Any] | None: JSON}


class Meta(Base):
    __tablename__ = "suite_meta"
    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[str] = mapped_column(String(200))


class Product(Base):
    __tablename__ = "products"
    id: Mapped[int] = mapped_column(primary_key=True)
    sku: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(100))
    ingredients_json: Mapped[list[Any]]
    dosage: Mapped[str] = mapped_column(Text)
    price: Mapped[float]
    url: Mapped[str] = mapped_column(Text)
    units_sold_90d: Mapped[int]
    certifications: Mapped[list[Any]]
    current_description: Mapped[str] = mapped_column(Text)
    is_top_10: Mapped[bool]
    rank: Mapped[int | None]
    feed_json: Mapped[dict[str, Any]]  # the whole row, with the optional fields


class CompetitorBenchmark(Base):
    __tablename__ = "competitor_benchmarks"
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    competitor_name: Mapped[str] = mapped_column(String(200))
    competitor_url: Mapped[str] = mapped_column(Text)
    rank_google: Mapped[int | None]  # empty when the order came from another search tool
    search_source: Mapped[str] = mapped_column(String(20))
    rank_ai_share_of_voice: Mapped[float]
    extracted_attributes_json: Mapped[dict[str, Any]]
    claims_json: Mapped[list[Any]]
    image_urls_json: Mapped[list[Any]]
    video_urls_json: Mapped[list[Any]]
    scraped_at: Mapped[datetime] = mapped_column(default=now)


class TrendingIntelligence(Base):
    __tablename__ = "trending_intelligence"
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    category: Mapped[str] = mapped_column(String(100))
    product_name: Mapped[str] = mapped_column(String(300))
    source_url: Mapped[str] = mapped_column(Text)
    key_phrases_json: Mapped[list[Any]]
    discovery_queries_json: Mapped[list[Any]]
    attributes_json: Mapped[dict[str, Any]]
    image_urls_json: Mapped[list[Any]]
    video_urls_json: Mapped[list[Any]]
    discovered_at: Mapped[datetime] = mapped_column(default=now)


class AiVisibility(Base):
    """One question put to one AI engine, with its answer and every address it cited."""

    __tablename__ = "ai_visibility"
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    engine: Mapped[str] = mapped_column(String(40))
    prompt: Mapped[str] = mapped_column(Text)
    prompt_kind: Mapped[str] = mapped_column(String(20))
    answer: Mapped[str] = mapped_column(Text)
    cited_urls_json: Mapped[list[Any]]
    names_us: Mapped[bool]
    names_leader: Mapped[bool]
    asked_at: Mapped[datetime] = mapped_column(default=now)


class Audit(Base):
    __tablename__ = "audits"
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    competitor_id: Mapped[int | None] = mapped_column(ForeignKey("competitor_benchmarks.id"))
    seo_score: Mapped[float]
    aeo_score: Mapped[float]
    geo_score: Mapped[float]
    overall_score: Mapped[float]
    competitor_overall_score: Mapped[float | None]
    competitor_scores_json: Mapped[dict[str, Any]]
    page_source: Mapped[str] = mapped_column(String(20))  # "page" or "feed"
    questions_json: Mapped[list[Any]]
    off_page_json: Mapped[dict[str, Any]]
    gap_matrix_json: Mapped[list[Any]]
    projected_json: Mapped[dict[str, Any] | None]  # the same audit on our new page
    created_at: Mapped[datetime] = mapped_column(default=now)


class ActionPlan(Base):
    __tablename__ = "action_plans"
    id: Mapped[int] = mapped_column(primary_key=True)
    audit_id: Mapped[int] = mapped_column(ForeignKey("audits.id"), index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    channel: Mapped[str] = mapped_column(String(20))
    priority: Mapped[str] = mapped_column(String(10))
    expected_lift: Mapped[float]
    task_title: Mapped[str] = mapped_column(String(300))
    task_instructions: Mapped[str] = mapped_column(Text)
    target_keywords_json: Mapped[list[Any]]
    status: Mapped[str] = mapped_column(String(20))  # accepted, dismissed, needs_person, done


class CompetitorSnapshot(Base):
    """What rivals showed on one platform when a program was run."""

    __tablename__ = "competitor_snapshots"
    id: Mapped[int] = mapped_column(primary_key=True)
    program: Mapped[str] = mapped_column(String(20), index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    items_json: Mapped[list[Any]]
    note: Mapped[str] = mapped_column(Text, default="")
    captured_at: Mapped[datetime] = mapped_column(default=now)


class ContentAsset(Base):
    """Every draft of every program. One row in the review grid."""

    __tablename__ = "content_assets"
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    action_plan_id: Mapped[int | None] = mapped_column(ForeignKey("action_plans.id"))
    program: Mapped[str] = mapped_column(String(20), index=True)
    channel: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(300))
    draft_json: Mapped[dict[str, Any]]  # what the writer wrote and a person may edit
    context_json: Mapped[dict[str, Any]]  # the facts and tasks it was written from
    strategy_json: Mapped[dict[str, Any] | None]
    payload_json: Mapped[dict[str, Any]]  # what will be sent or exported
    before_json: Mapped[dict[str, Any] | None]  # the text it replaces, for a comparison
    body_markdown: Mapped[str] = mapped_column(Text)
    schema_json_ld: Mapped[dict[str, Any] | None]
    attached_images_json: Mapped[list[Any]]  # reference only: other brands own them
    attached_videos_json: Mapped[list[Any]]
    revision_count: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(20), index=True)
    updated_at: Mapped[datetime] = mapped_column(default=now, onupdate=now)


class JudgeEvaluation(Base):
    __tablename__ = "judge_evaluations"
    id: Mapped[int] = mapped_column(primary_key=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("content_assets.id"), index=True)
    revision: Mapped[int]
    judge_model: Mapped[str] = mapped_column(String(80))
    seo_aeo_geo_score: Mapped[float]
    conversion_score: Mapped[float]
    channel_authenticity_score: Mapped[float]
    compliance_passed: Mapped[bool]
    compliance_flags_json: Mapped[list[Any]]
    overall_score: Mapped[float]
    critique: Mapped[str] = mapped_column(Text)
    draft_markdown: Mapped[str] = mapped_column(Text)  # the text that was judged
    rule_flags_json: Mapped[list[Any]]  # the part of the flags found by fixed rules
    evaluated_at: Mapped[datetime] = mapped_column(default=now)


class SyndicationQueue(Base):
    __tablename__ = "syndication_queue"
    id: Mapped[int] = mapped_column(primary_key=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("content_assets.id"), index=True)
    target: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20))  # approved, exported, published
    payload_json: Mapped[dict[str, Any]]
    exported_to: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(default=now, onupdate=now)


class AuditLog(Base):
    """Each entry seals the one before it, so a later edit shows."""

    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[str] = mapped_column(String(40))
    actor: Mapped[str] = mapped_column(String(100))
    event: Mapped[str] = mapped_column(String(60))
    detail_json: Mapped[dict[str, Any]]
    prev_hash: Mapped[str] = mapped_column(String(64))
    # Unique, so two writers can't both follow the same entry.
    hash: Mapped[str] = mapped_column(String(64), unique=True)


def _seal(row: AuditLog) -> str:
    body = [row.prev_hash, row.at, row.actor, row.event, row.detail_json]
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def log(db: Session, actor: str, name: str, **detail: Any) -> None:
    db.flush()
    last = db.scalar(select(AuditLog).order_by(AuditLog.id.desc()).limit(1))
    row = AuditLog(
        at=now().isoformat(timespec="milliseconds"), actor=actor, event=name, detail_json=detail,
        prev_hash=last.hash if last else "0" * 64,
    )  # fmt: skip
    row.hash = _seal(row)
    db.add(row)
    db.flush()


def intact(db: Session) -> bool:
    before = "0" * 64
    for row in db.scalars(select(AuditLog).order_by(AuditLog.id)):
        if row.prev_hash != before or row.hash != _seal(row):
            return False
        before = row.hash
    return True


def connect(settings: Settings) -> Engine:
    if settings.url.startswith("sqlite"):
        DATA.mkdir(parents=True, exist_ok=True)
        # Writers wait for each other instead of failing.
        engine = create_engine(settings.url, connect_args={"timeout": 30})

        @event.listens_for(engine, "connect")
        def _setup(connection: Any, _: Any) -> None:
            connection.execute("PRAGMA foreign_keys=ON")

        return engine
    return create_engine(settings.url, pool_pre_ping=True)


def migrate(settings: Settings) -> Engine:
    engine = connect(settings)
    Base.metadata.create_all(engine)
    mode = "live" if settings.live else "demo"
    with Session(engine) as db:
        known = {m.key: m.value for m in db.scalars(select(Meta))}
        if known.get("mode", mode) != mode:
            raise SettingsError(f"This database holds a {known['mode']} run, not a {mode} run.")
        if known.get("schema", SCHEMA_VERSION) != SCHEMA_VERSION:
            raise SettingsError("This database was made by another version. Use a new one.")
        if not known:
            db.add_all([Meta(key="mode", value=mode), Meta(key="schema", value=SCHEMA_VERSION)])
            db.commit()
    return engine


@contextmanager
def session(engine: Engine) -> Iterator[Session]:
    """Commits at the end, or undoes everything if something fails."""
    with Session(engine, expire_on_commit=False) as db, db.begin():
        yield db


def main() -> int:
    """``python -m shared.db --mode live`` makes or updates the tables. Every program also does
    this by itself when it starts."""
    import argparse

    from shared.config import load

    parser = argparse.ArgumentParser(description="Make the database tables.")
    parser.add_argument("--mode", choices=("dry-run", "live"), default="dry-run")
    try:
        engine = migrate(load(live=parser.parse_args().mode == "live"))
    except SettingsError as e:
        print(f"Stopped: {e}")
        return 1
    print(f"Ready: {engine.url.render_as_string(hide_password=True)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
