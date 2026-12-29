"""Creative Studio service: run campaigns, record human approval, publish the bundle."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import uuid
import zipfile
from dataclasses import dataclass
from datetime import datetime
from io import BytesIO

from src.catalog.store import Catalog
from src.database.connection import session_scope
from src.database.models import Campaign
from src.security.audit import AuditLogger
from src.studio.agents import evidence
from src.studio.auditor import check_citations, check_rules
from src.studio.renderer import (
    IMAGE_DIR,
    data_uri,
    disclaimers,
    render_catalog_pdf,
    render_html,
)
from src.studio.schemas import CampaignBrief, CampaignStatus, Channel, StudioState
from src.studio.workflow import build_studio
from src.utils.config import Config

logger = logging.getLogger(__name__)
_MATERIAL_ID = re.compile(r"[HRSY]\d{4}_[A-Za-z0-9_]{3,50}")


class StudioError(ValueError):
    """A request the studio refuses. The message is safe to show to the user."""


@dataclass(frozen=True)
class CampaignView:
    state: StudioState
    reviewer: str | None
    reviewed_at: datetime | None
    review_note: str | None
    material_id: str | None
    content_sha256: str | None


def content_hash(state: StudioState, catalog: Catalog) -> str:
    """Fingerprint of everything a reviewer approves: copy, items, legal text and catalog."""
    payload = {
        "assets": [a.model_dump(mode="json") for a in state.assets],
        "items": state.plan.item_numbers if state.plan else [],
        "legal": disclaimers(catalog),
        "catalog": catalog.data.model_dump(mode="json"),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


class StudioService:
    def __init__(self, catalog: Catalog, config: Config, engine, audit: AuditLogger) -> None:
        self.catalog = catalog
        self.config = config
        self.engine = engine
        self.audit = audit
        self._graph = build_studio(catalog, config, self._save)

    def _save(self, state: StudioState) -> None:
        with session_scope(self.engine) as db:
            row = db.query(Campaign).filter_by(campaign_id=state.campaign_id).one_or_none()
            if row is None:
                row = Campaign(campaign_id=state.campaign_id, name=state.brief.name)
                db.add(row)
            row.status = str(state.status)
            row.state_json = state.model_dump_json()

    def run(self, brief: CampaignBrief) -> StudioState:
        """Run every agent. Failures are saved and returned with status FAILED."""
        campaign_id = str(uuid.uuid4())
        state = StudioState(
            campaign_id=campaign_id, brief=brief, catalog_sha256=self.catalog.data.source_sha256
        )
        self._save(state)
        self.audit.log(call_id=campaign_id, action="campaign_started", user="studio")
        try:
            state = self._graph.invoke({"studio": state})["studio"]
        except Exception as e:
            logger.exception("Creative Studio run failed")
            state = self.get(campaign_id).state
            state.status = CampaignStatus.FAILED
            self._save(state)
            self.audit.log(
                call_id=campaign_id,
                action="campaign_failed",
                user="studio",
                details={"error": str(e)[:500]},
            )
            raise StudioError(f"The campaign stopped: {str(e)[:300]}") from e
        self.audit.log(
            call_id=campaign_id,
            action="campaign_audited",
            user="studio",
            details={"status": str(state.status), "attempts": state.attempt},
        )
        return state

    def get(self, campaign_id: str) -> CampaignView:
        with session_scope(self.engine) as db:
            row = db.query(Campaign).filter_by(campaign_id=campaign_id).one_or_none()
            if row is None:
                raise StudioError("That campaign does not exist.")
            return CampaignView(
                state=StudioState.model_validate_json(row.state_json),
                reviewer=row.reviewer,
                reviewed_at=row.reviewed_at,
                review_note=row.review_note,
                material_id=row.material_id,
                content_sha256=row.content_sha256,
            )

    def list(self, limit: int = 50) -> list[tuple[str, str, str]]:
        """(campaign_id, name, status), newest first."""
        with session_scope(self.engine) as db:
            rows = db.query(Campaign).order_by(Campaign.id.desc()).limit(limit).all()
            return [(r.campaign_id, r.name, r.status) for r in rows]

    def review(
        self,
        campaign_id: str,
        reviewer: str,
        approve: bool,
        note: str = "",
        material_id: str = "",
    ) -> None:
        """Record a person's decision. Only copy that passed the audit can be approved."""
        reviewer, material_id = reviewer.strip(), material_id.strip()
        if not reviewer:
            raise StudioError("Enter the reviewer's name.")
        if material_id and not _MATERIAL_ID.fullmatch(material_id):
            raise StudioError("The material ID should look like Y0036_26_1234567890_C.")
        if material_id == self.catalog.data.source_material_id:
            raise StudioError("That ID belongs to the source booklet. New material needs its own.")
        state = self.get(campaign_id).state
        if state.status != CampaignStatus.PENDING_REVIEW:
            raise StudioError(f"This campaign is {state.status}, so it can't be reviewed.")
        state.status = CampaignStatus.APPROVED if approve else CampaignStatus.REJECTED
        digest = content_hash(state, self.catalog)
        with session_scope(self.engine) as db:
            row = db.query(Campaign).filter_by(campaign_id=campaign_id).one()
            row.status = str(state.status)
            row.state_json = state.model_dump_json()
            row.reviewer = reviewer[:100]
            row.review_note = note.strip() or None
            row.reviewed_at = datetime.now()
            row.material_id = material_id or None
            row.content_sha256 = digest
        self.audit.log(
            call_id=campaign_id,
            action="campaign_approved" if approve else "campaign_rejected",
            user=reviewer[:100],
            details={"content_sha256": digest, "material_id": material_id or None},
        )

    def preview(self, campaign_id: str, channel: Channel) -> str:
        view = self.get(campaign_id)
        for asset in view.state.assets:
            if asset.channel == channel:
                return render_html(
                    view.state, asset, self.catalog, view.material_id, image=data_uri
                )
        raise StudioError("This campaign has no piece for that channel yet.")

    def publish(self, campaign_id: str) -> bytes:
        """Build the ZIP. Refuses anything unapproved or changed since approval."""
        view = self.get(campaign_id)
        state = view.state
        if state.status != CampaignStatus.APPROVED or not view.reviewer or state.plan is None:
            raise StudioError("A person must approve this campaign before it can be published.")
        if content_hash(state, self.catalog) != view.content_sha256:
            raise StudioError("The content or catalog changed after approval. Run it again.")
        allowed = set(evidence(state.plan, self.catalog))
        issues = check_rules(state.brief, state.assets, self.catalog)
        issues += check_citations(state.brief, state.assets, self.catalog, allowed)[0]
        if issues:
            raise StudioError(f"The final check failed: {issues[0].description}")

        used: set[str] = set(state.plan.item_numbers)
        buf = BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for asset in state.assets:
                page = render_html(state, asset, self.catalog, view.material_id)
                z.writestr(f"{asset.channel.lower()}.html", page)
                if asset.channel == Channel.CATALOG:
                    used |= {p.item_number for p in self.catalog.products}
                    pdf = render_catalog_pdf(asset, self.catalog, view.material_id)
                    z.writestr("catalog.pdf", pdf)
            for number in sorted(used):
                path = IMAGE_DIR / f"{number}.jpg"
                if path.exists():
                    z.write(path, f"images/{number}.jpg")
            z.writestr("manifest.json", self._manifest(view))
        self.audit.log(
            call_id=campaign_id,
            action="campaign_published",
            user=view.reviewer,
            details={"content_sha256": view.content_sha256},
        )
        return buf.getvalue()

    def _manifest(self, view: CampaignView) -> str:
        """Sidecar that ties each published sentence to its source."""
        state, d = view.state, self.catalog.data
        claims = [
            {
                "channel": asset.channel,
                "field": field,
                "text": claim.text,
                "sources": {r: self.catalog.resolve(r) for r in claim.citation_ref_ids},
            }
            for asset in state.assets
            for field, claim in asset.claims()
        ]
        return json.dumps(
            {
                "campaign_id": state.campaign_id,
                "name": state.brief.name,
                "material_id": view.material_id,
                "approved_by": view.reviewer,
                "approved_at": view.reviewed_at.isoformat() if view.reviewed_at else None,
                "content_sha256": view.content_sha256,
                "source": {"document": d.source_doc, "sha256": d.source_sha256},
                "claims": claims,
                "timeline": [m.model_dump(mode="json") for m in state.timeline],
                "visual_briefs": [v.model_dump(mode="json") for v in state.visuals],
                "audit": state.report.model_dump(mode="json") if state.report else None,
                "log": [e.model_dump(mode="json") for e in state.log],
            },
            indent=2,
            ensure_ascii=False,
        )
