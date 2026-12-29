import io
import json
import zipfile
from datetime import date
from unittest.mock import MagicMock, patch

import pytest

from src.catalog.store import get_catalog
from src.security.audit import AuditLogger
from src.services.studio import StudioError, StudioService
from src.studio import agents, auditor
from src.studio.renderer import disclaimers
from src.studio.schemas import (
    CampaignBrief,
    CampaignStatus,
    Channel,
    ClaimItem,
    CopyAsset,
)

CATALOG = get_catalog()
CONFIG = MagicMock(llm_provider="openai", llm_timeout_seconds=5)


def brief(**changes) -> CampaignBrief:
    values = {"name": "T", "channels": [Channel.EMAIL], "categories": ["Allergy"], **changes}
    return CampaignBrief(**values)


def asset(text: str, *refs: str) -> CopyAsset:
    ok = ClaimItem(text="Use your OTC benefit.", citation_ref_ids=["fact:no_rollover"])
    claim = ClaimItem(text=text, citation_ref_ids=list(refs) or ["fact:no_rollover"])
    return CopyAsset(channel=Channel.EMAIL, headline=ok, body=[claim], call_to_action=ok)


def rules_hit(text: str, *refs: str) -> set[str]:
    b = brief(item_numbers=["2003", "1927"])
    allowed = set(agents.evidence(agents.run_strategist(b, CATALOG), CATALOG))
    draft = [asset(text, *refs)]
    issues = auditor.check_rules(b, draft, CATALOG)
    issues += auditor.check_citations(b, draft, CATALOG, allowed)[0]
    return {i.rule_id for i in issues}


@pytest.fixture
def service(db_engine):
    return StudioService(CATALOG, CONFIG, db_engine, AuditLogger(engine=db_engine))


@pytest.mark.parametrize(
    ("text", "refs", "rule"),
    [
        ("Get free items.", (), "G-04-FREE"),
        ("You have unlimited items.", (), "G-04-UNLIMITED"),
        ("This cures a cold.", (), "G-04-HEALTH"),
        ("These are the best prices.", (), "G-04-SUPERLATIVE"),
        ("Act now.", (), "G-04-PRESSURE"),
        ("Use your 2025 benefit.", (), "G-05"),
        ("You get $50 to spend.", (), "G-01"),
        ("Cetirizine HCL (Allergy Tablets) is $8.25.", ("item:2003",), "G-01"),
        ("Cetirizine HCL (Allergy Tablets) is in the catalog.", (), "G-01"),
        ("Use your card.", ("fact:made_up",), "G-02"),
        ("Use your card.", ("item:1004",), "G-02"),  # real, but not part of this campaign
    ],
)
def test_bad_claims_are_blocked(text, refs, rule):
    assert rule in rules_hit(text, *refs)


def test_product_names_do_not_trip_word_rules():
    text = "Benadryl Allergy Liqui-Gels Dye-Free is $10.25."
    assert rules_hit(text, "item:1927") == set()


def test_hard_reading_level_is_blocked():
    text = (
        "Supplemental pharmaceutical reimbursement eligibility necessitates comprehensive "
        "documentation regarding individualized beneficiary circumstances and authorization."
    )
    assert "READ-01" in rules_hit(text)


@pytest.mark.parametrize("category", CATALOG.categories)
def test_standard_copy_passes_for_every_section(category):
    items = [p.item_number for p in CATALOG.products if p.category == category][:3]
    b = brief(categories=[category], channels=list(Channel), item_numbers=items)
    plan = agents.run_strategist(b, CATALOG)
    copy = agents.template_copy(b, plan, CATALOG)
    allowed = set(agents.evidence(plan, CATALOG))
    assert auditor.check_rules(b, copy, CATALOG) == []
    assert auditor.check_citations(b, copy, CATALOG, allowed)[0] == []


def test_strategist_avoids_restricted_items_and_rejects_unknown_ones():
    plan = agents.run_strategist(brief(categories=["Antacids & Acid Reducers"]), CATALOG)
    assert not [n for n in plan.item_numbers if CATALOG.get(n).part_b_d]
    with pytest.raises(ValueError):
        agents.run_strategist(brief(item_numbers=["9999"]), CATALOG)


def test_publish_needs_human_approval_and_builds_a_complete_bundle(service):
    state = service.run(brief(channels=list(Channel)))
    assert state.status == CampaignStatus.PENDING_REVIEW
    with pytest.raises(StudioError, match="must approve"):
        service.publish(state.campaign_id)
    with pytest.raises(StudioError, match="reviewer"):
        service.review(state.campaign_id, " ", approve=True)
    with pytest.raises(StudioError, match="source booklet"):
        own = CATALOG.data.source_material_id
        service.review(state.campaign_id, "R", approve=True, material_id=own)
    service.review(state.campaign_id, "R. Viewer", approve=True)

    bundle = zipfile.ZipFile(io.BytesIO(service.publish(state.campaign_id)))
    names = bundle.namelist()
    page = bundle.read("catalog.html").decode()
    assert "catalog.pdf" in names
    assert len([n for n in names if n.startswith("images/")]) == 628
    assert page.count('<td class="num">') == 628
    assert "pending. Not for distribution" in page
    manifest = json.loads(bundle.read("manifest.json"))
    assert manifest["approved_by"] == "R. Viewer"
    assert all(all(c["sources"].values()) for c in manifest["claims"])


def test_rejected_and_changed_campaigns_cannot_be_published(service):
    rejected = service.run(brief())
    service.review(rejected.campaign_id, "R", approve=False)
    with pytest.raises(StudioError):
        service.publish(rejected.campaign_id)

    changed = service.run(brief())
    service.review(changed.campaign_id, "R", approve=True)
    state = service.get(changed.campaign_id).state
    state.assets[0].headline.text = "Your OTC card is here"
    service._save(state)
    with pytest.raises(StudioError, match="changed after approval"):
        service.publish(changed.campaign_id)


def test_legal_text_is_in_every_piece(service):
    from html import unescape

    state = service.run(brief(channels=list(Channel)))
    for channel in Channel:
        page = unescape(service.preview(state.campaign_id, channel))
        assert all(block in page for block in disclaimers(CATALOG))


@patch("src.studio.workflow.auditor.check_meaning", return_value=[])
@patch("src.studio.workflow.agents.llm_copy")
def test_ai_copy_is_sent_back_with_its_problems(llm_copy, _meaning, service):
    llm_copy.side_effect = [[asset("Get free items.")], [asset("Unused amounts do not roll over.")]]
    state = service.run(brief(copy_engine="llm"))
    assert state.status == CampaignStatus.PENDING_REVIEW
    assert state.attempt == 2
    assert llm_copy.call_args_list[1].args[3][0].rule_id == "G-04-FREE"


@patch("src.studio.workflow.agents.llm_copy", return_value=[asset("Get free items.")])
def test_ai_copy_escalates_after_three_retries(llm_copy, service):
    state = service.run(brief(copy_engine="llm"))
    assert state.status == CampaignStatus.ESCALATED
    assert llm_copy.call_count == 4  # first draft plus three retries
    with pytest.raises(StudioError):
        service.review(state.campaign_id, "R", approve=True)


@patch("src.studio.auditor.get_llm")
def test_meaning_check_fails_closed(get_llm):
    model = get_llm.return_value.with_structured_output.return_value
    model.invoke.return_value = auditor._Verdicts(verdicts=[])
    issues = auditor.check_meaning([asset("Anything.")], CATALOG, "openai", 5)
    assert len(issues) == 3


@patch("src.studio.workflow.agents.llm_copy", side_effect=RuntimeError("model is down"))
def test_model_failure_is_recorded(_llm, service):
    with pytest.raises(StudioError, match="model is down"):
        service.run(brief(copy_engine="llm"))
    assert service.list()[0][2] == "FAILED"


def test_timeline_skips_weekends_and_unused_channels():
    friday = date(2027, 1, 1)
    plan = agents.run_project_manager(brief(channels=[Channel.EMAIL]), friday)
    days = [d for m in plan for d in (m.start, m.due)]
    assert days[0] == date(2027, 1, 4)
    assert days == sorted(days)
    assert all(d.weekday() < 5 for d in days)
    assert not [m for m in plan if "print" in m.task.lower()]
    assert plan[-1].task == "Publish"


def test_visual_check_finds_low_contrast_and_missing_photos():
    b = brief(item_numbers=["2003"])
    plan, visuals = agents.run_strategist(b, CATALOG), agents.run_visual_director(b)
    assert auditor.check_visuals(b, plan, visuals) == []
    visuals[0].palette = {**visuals[0].palette, "primary": "#EEEEEE"}
    plan.item_numbers.append("0000")
    rules = [i.rule_id for i in auditor.check_visuals(b, plan, visuals)]
    assert rules == ["VIS-02", "VIS-03"]
    assert auditor.check_visuals(b, plan, [])[0].rule_id == "VIS-01"


def test_run_records_verdicts_and_timeline(service):
    state = service.run(brief())
    assert state.report.copy_verdict == state.report.visuals_verdict == "APPROVED"
    assert [e.agent for e in state.log][-2:] == ["compliance_auditor", "project_manager"]
    assert state.timeline
