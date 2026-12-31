"""The growth suite: rules, the draft loop, approval, exports and the platform adapters.

No test uses the network. The platform adapters talk to a stand-in that records each request.
"""

from __future__ import annotations

import asyncio
import csv
import io
import json
import sqlite3
import sys
from collections.abc import Iterator
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

import httpx
import pytest

SUITE = Path(__file__).resolve().parents[2] / "brand-ai-growth-suite"
sys.path.insert(0, str(SUITE))

from aeo_engine import run as aeo  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from prog1_ai_feed_publisher import run as feeds  # noqa: E402
from prog2_openai_ads import run as chat_ads  # noqa: E402
from prog2_openai_ads.deliver import OpenAIAds, bulk_job  # noqa: E402
from prog3_meta_ads import run as meta_ads  # noqa: E402
from prog3_meta_ads.deliver import MetaAds, PartlyCreatedError  # noqa: E402
from prog4_google_ads import run as google_ads  # noqa: E402
from shared import compliance, config, db, evidence, hitl_ui, ingest, queue, services  # noqa: E402
from shared.net import BudgetError, CallError, Http  # noqa: E402
from shared.schemas import FeedItem  # noqa: E402
from shared.work import WorkError  # noqa: E402
from sqlalchemy import select  # noqa: E402

FEED = SUITE / "data" / "seed_products.json"
ITEMS = {i.sku: i for i in ingest.read(FEED)}
CREATINE, MAGNESIUM = ITEMS["EXN-CRE-300"], ITEMS["EXN-MAG-120"]


@pytest.fixture
def place(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> config.Settings:
    for name in ("GROWTH_BRAND", "GROWTH_DOMAIN", "GROWTH_WRITER", "GROWTH_JUDGE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GROWTH_DATABASE_URL", f"sqlite:///{(tmp_path / 'suite.db').as_posix()}")
    monkeypatch.setenv("GROWTH_OUTPUT", str(tmp_path / "out"))
    return config.load()


@pytest.fixture(scope="module")
def ready(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """One product through every program, made once. Each test gets its own copy."""
    path = tmp_path_factory.mktemp("growth") / "ready.db"
    with pytest.MonkeyPatch.context() as env:
        env.setenv("GROWTH_DATABASE_URL", f"sqlite:///{path.as_posix()}")
        sku = ["--sku", "EXN-CRE-300"]
        assert aeo.main(["--limit-skus", "1"]) == 0
        assert feeds.main(sku) == 0
        assert chat_ads.main([*sku, "--budget", "300", "--goal", "clicks"]) == 0
        assert meta_ads.main([*sku, "--ad-account", "act_1234567890"]) == 0
        assert google_ads.main([*sku, "--customer-id", "123-456-7890"]) == 0
    return path


@pytest.fixture
def everything(ready: Path, place: config.Settings, tmp_path: Path) -> config.Settings:
    with sqlite3.connect(ready) as source, sqlite3.connect(tmp_path / "suite.db") as copy:
        source.backup(copy)
    return place


def assets(settings: config.Settings) -> dict[tuple[str, str], int]:
    with db.session(db.migrate(settings)) as s:
        return {(a.program, a.channel): a.id for a in s.scalars(select(db.ContentAsset))}


def status(settings: config.Settings, number: int) -> str:
    with db.session(db.migrate(settings)) as s:
        found = s.get(db.ContentAsset, number)
        assert found is not None
        return found.status


# --- inventory ------------------------------------------------------------------------


def test_only_the_ten_best_sellers_are_worked_on(place: config.Settings) -> None:
    items = ingest.read(FEED)
    assert len(items) == 12
    with db.session(db.migrate(place)) as s:
        top = ingest.save(s, items)
        assert len(top) == 10
        sales = [p.units_sold_90d * p.price for p in top]
        assert sales == sorted(sales, reverse=True)


def test_a_csv_feed_reads_like_a_json_feed(tmp_path: Path) -> None:
    path = tmp_path / "feed.csv"
    path.write_text(
        "sku,name,category,ingredients,dosage,price,url,units_sold_90d,certifications\n"
        "A-1,Zinc 30 Tablets,Minerals,Zinc=15 mg | Copper=1 mg,Take one a day.,9.5,"
        "https://shop.example/zinc,12,USP | NSF\n",
        encoding="utf-8",
    )
    (item,) = ingest.read(path)
    assert [(i.name, i.amount) for i in item.ingredients] == [("Zinc", "15 mg"), ("Copper", "1 mg")]
    assert item.certifications == ["USP", "NSF"]


def test_a_broken_feed_names_the_item(tmp_path: Path) -> None:
    path = tmp_path / "feed.json"
    path.write_text(json.dumps([{**CREATINE.model_dump(), "price": -1}]), encoding="utf-8")
    with pytest.raises(ingest.FeedError, match="item 1, price"):
        ingest.read(path)


# --- fixed rules ----------------------------------------------------------------------


def flags(text: str, item: FeedItem = CREATINE, ad: bool = False) -> list[str]:
    return compliance.flags({"body": text}, item, evidence.find(item), ad)


@pytest.mark.parametrize(
    "text",
    [
        "It cures cancer.",
        "Guaranteed to work.",
        "I've been taking it for years.",
        "Our creatine is USP verified.",
        "Studies of 9,999 adults show it.",
        "See https://spam.example for more.",
        "Certification ensures safety for athletes.",
        "Competitor A has less.",
        "| Amount | 5 g | Other brands: 3 g |",
        "Only $1.99 today.",
        "Reviewed by Dr. Adams.",
        "This is supported by [E99].",
    ],
)
def test_text_that_must_never_go_out_is_flagged(text: str) -> None:
    assert flags(text), text


@pytest.mark.parametrize(
    "text",
    [
        "A serving has 5 g of creatine monohydrate.",
        "Can I take it every day?",
        "Fiber aids digestion.",
        "0:55 Studies show how it works.",
        "Look for a USP seal on any label.",
        "| What to check | Why it matters | This product |",
        "It costs $29.99.",
    ],
)
def test_honest_text_passes(text: str) -> None:
    assert flags(text) == []


def test_absorption_needs_a_source() -> None:
    text = "It is highly bioavailable."
    assert flags(text, CREATINE)
    assert not flags(text, MAGNESIUM)  # one quoted source is about exactly that


def test_an_ad_may_not_suggest_a_reader_is_ill() -> None:
    assert flags("Are you tired of it all?", ad=True)
    assert not flags("Are you tired of it all?", ad=False)


# --- drafts ---------------------------------------------------------------------------


def test_every_program_queues_drafts_and_publishes_nothing(everything: config.Settings) -> None:
    found = assets(everything)
    assert set(found) == {("aeo", c) for c in config.CHANNELS} | {
        ("feeds", "feed"), ("openai_ads", "chatgpt"), ("meta_ads", "meta"),
        ("google_ads", "google")}  # fmt: skip
    assert {status(everything, n) for n in found.values()} == {"pending_hitl"}
    assert not everything.output.exists()


def test_a_failed_first_draft_is_rewritten(everything: config.Settings) -> None:
    reddit = assets(everything)["aeo", "reddit"]
    with db.session(db.migrate(everything)) as s:
        rows = list(s.scalars(
            select(db.JudgeEvaluation).where(db.JudgeEvaluation.asset_id == reddit)
            .order_by(db.JudgeEvaluation.id)
        ))  # fmt: skip
        assert [r.compliance_passed for r in rows] == [False, True]
        assert rows[0].rule_flags_json


def test_campaigns_are_always_paused(everything: config.Settings) -> None:
    with db.session(db.migrate(everything)) as s:
        by = {a.program: a.payload_json for a in s.scalars(select(db.ContentAsset))}
    assert by["meta_ads"]["campaign"]["status"] == by["meta_ads"]["ad_set"]["status"] == "PAUSED"
    assert by["meta_ads"]["ad_set"]["targeting"]["age_min"] == 18
    assert by["google_ads"]["campaign"]["status"] == "PAUSED"
    assert by["openai_ads"]["campaign"]["status"] == by["openai_ads"]["ad_group"]["status"]
    assert by["openai_ads"]["campaign"]["status"] == "paused"
    google = by["google_ads"]["ad"]
    assert max(map(len, google["headlines"])) <= 30
    assert max(map(len, google["descriptions"])) <= 90


def test_demo_and_live_data_never_mix(everything: config.Settings) -> None:
    with pytest.raises(config.SettingsError):
        db.migrate(replace(everything, live=True))


def test_writer_and_judge_must_differ() -> None:
    same = config.Settings(live=True, writer="openai:a", judge="openai:a", keys={"openai": "k"})
    with pytest.raises(config.SettingsError, match="different"):
        config.check(same)


# --- approval -------------------------------------------------------------------------


def test_nothing_is_exported_before_approval(everything: config.Settings) -> None:
    engine, number = db.migrate(everything), assets(everything)["feeds", "feed"]
    with pytest.raises(WorkError, match="approved"):
        queue.export(engine, everything, number, "Sam")
    queue.approve(engine, number, "Sam")
    with pytest.raises(WorkError, match="is approved"):
        queue.approve(engine, number, "Alex")
    folder = Path(queue.export(engine, everything, number, "Sam"))
    row = json.loads((folder / "openai.jsonl").read_text(encoding="utf-8"))
    assert row["item_id"] == "EXN-CRE-300"
    assert row["price"] == "29.99 USD"
    assert len(ET.parse(folder / "google.xml").findall("./channel/item")) == 1
    assert "exn-cre-300.md" in (folder / "llms.txt").read_text(encoding="utf-8")


def test_an_edit_that_breaks_a_rule_is_refused(everything: config.Settings) -> None:
    engine, number = db.migrate(everything), assets(everything)["aeo", "blog"]
    with db.session(engine) as s:
        draft = dict(s.get(db.ContentAsset, number).draft_json)  # type: ignore[union-attr]
    with pytest.raises(WorkError, match="Fix this first"):
        queue.approve(engine, number, "Sam", {**draft, "title": "Creatine cures diabetes"})
    assert status(everything, number) == "pending_hitl"
    queue.approve(engine, number, "Sam", {**draft, "title": "How to read a creatine label"})
    with db.session(engine) as s:
        asset = s.get(db.ContentAsset, number)
        assert asset is not None
        assert asset.title == "How to read a creatine label"
        assert db.intact(s)


def test_the_judge_can_be_overruled_only_with_a_reason(everything: config.Settings) -> None:
    engine, number = db.migrate(everything), assets(everything)["aeo", "pdp"]
    with db.session(engine) as s:
        last = queue._last(s, number)
        last.compliance_flags_json = ["Sounds too strong"]
    with pytest.raises(WorkError, match="Write why"):
        queue.approve(engine, number, "Sam")
    queue.approve(engine, number, "Sam", reason="Checked against the source.")


def test_a_changed_log_is_noticed(everything: config.Settings) -> None:
    with db.session(db.migrate(everything)) as s:
        assert db.intact(s)
        s.scalars(select(db.AuditLog)).first().actor = "Someone else"  # type: ignore[union-attr]
        s.flush()
        assert not db.intact(s)


def test_simulated_products_are_never_sent(everything: config.Settings) -> None:
    engine = db.migrate(everything)
    number = assets(everything)["meta_ads", "meta"]
    queue.approve(engine, number, "Sam")
    with pytest.raises(WorkError, match="simulated"):
        asyncio.run(queue.push(engine, everything, number, "Sam"))
    assert status(everything, number) == "approved"


def test_every_draft_can_be_exported(everything: config.Settings) -> None:
    engine = db.migrate(everything)
    for (program, channel), number in assets(everything).items():
        queue.approve(engine, number, "Sam")
        folder = Path(queue.export(engine, everything, number, "Sam"))
        assert list(folder.iterdir()), (program, channel)
        for file in folder.iterdir():
            assert "sampleton.example" not in file.read_text(encoding="utf-8")  # rivals' media


def test_google_editor_file_has_every_part(everything: config.Settings) -> None:
    engine, number = db.migrate(everything), assets(everything)["google_ads", "google"]
    queue.approve(engine, number, "Sam")
    folder = Path(queue.export(engine, everything, number, "Sam"))
    text = (folder / "google_ads_editor.csv").read_text(encoding="utf-8")
    rows = list(csv.DictReader(io.StringIO(text)))
    assert rows[0]["Campaign Status"] == "Paused"
    assert any(r["Ad type"] == "Responsive search ad" and r["Headline 15"] for r in rows)
    assert any(r["Criterion Type"] == "Campaign Negative Phrase" for r in rows)


# --- platform adapters ----------------------------------------------------------------


class Platform:
    """Answers like a platform and remembers what it was asked."""

    def __init__(self, fail_at: str = "") -> None:
        self.seen: list[tuple[str, dict[str, Any], httpx.Headers]] = []
        self.fail_at = fail_at

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.rsplit("/", 1)[-1]
        self.seen.append((path, json.loads(request.content or b"{}"), request.headers))
        if path == self.fail_at:
            return httpx.Response(400, json={"error": "no"})
        return httpx.Response(200, json={"id": f"{path}-{len(self.seen)}", "file_id": "file-1"})

    def http(self) -> Http:
        return Http(gap=0, transport=httpx.MockTransport(self))


def payload(settings: config.Settings, program: str) -> dict[str, Any]:
    with db.session(db.migrate(settings)) as s:
        query = select(db.ContentAsset).where(db.ContentAsset.program == program)
        return s.scalars(query).one().payload_json


def test_openai_ads_requests(everything: config.Settings) -> None:
    p, platform = payload(everything, "openai_ads"), Platform()
    made = asyncio.run(OpenAIAds(platform.http(), "secret").push(p, "asset-1"))
    assert [s[0] for s in platform.seen][:3] == ["campaigns", "ad_groups", "upload"]
    assert len(made["ads"]) == len(p["ads"])
    keys = [s[2]["idempotency-key"] for s in platform.seen]
    assert len(set(keys)) == len(keys)
    assert platform.seen[1][1]["campaign_id"] == made["campaign"]
    assert bulk_job(p)["validate_only"] is True


def test_meta_stops_and_reports_what_exists(everything: config.Settings) -> None:
    p, platform = payload(everything, "meta_ads"), Platform(fail_at="adcreatives")
    with pytest.raises(PartlyCreatedError) as e:
        asyncio.run(MetaAds(platform.http(), "secret").push(p, "1234567890", "99999"))
    assert set(e.value.made) == {"campaign", "ad_set", "ads"}
    assert [s[0] for s in platform.seen].count("adcreatives") == 1  # a create is never repeated
    assert all("secret" not in str(s[0]) for s in platform.seen)


def test_a_half_finished_push_is_locked_until_someone_looks(
    everything: config.Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine, number = db.migrate(everything), assets(everything)["meta_ads", "meta"]
    queue.approve(engine, number, "Sam")
    monkeypatch.setattr(queue, "_may_push", lambda *_: None)
    monkeypatch.setenv("META_SYSTEM_USER_TOKEN", "secret")
    monkeypatch.setenv("META_PAGE_ID", "99999")
    failing = Platform(fail_at="ads").http()
    with pytest.raises(WorkError, match="Look at the platform"):
        asyncio.run(queue.push(engine, everything, number, "Sam", failing))
    assert status(everything, number) == "check_platform"
    with pytest.raises(WorkError):
        asyncio.run(queue.push(engine, everything, number, "Sam", Platform().http()))
    queue.checked(engine, number, "Sam")
    asyncio.run(queue.push(engine, everything, number, "Sam", Platform().http()))
    assert status(everything, number) == "published"


def test_supplement_ads_on_chatgpt_need_openais_approval(
    everything: config.Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine, number = db.migrate(everything), assets(everything)["openai_ads", "chatgpt"]
    queue.approve(engine, number, "Sam")
    monkeypatch.setattr(queue, "_may_push", lambda *_: None)
    monkeypatch.setenv("OPENAI_ADS_API_KEY", "secret")
    monkeypatch.delenv("OPENAI_ADS_SUPPLEMENTS_APPROVED", raising=False)
    platform = Platform()
    with pytest.raises(WorkError, match="approved"):
        asyncio.run(queue.push(engine, everything, number, "Sam", platform.http()))
    assert not platform.seen
    assert status(everything, number) == "approved"


def test_google_operations_fit_the_real_library(everything: config.Settings) -> None:
    client_module = pytest.importorskip("google.ads.googleads.client")
    from prog4_google_ads.deliver import operations

    client = client_module.GoogleAdsClient(None, "token", use_proto_plus=True)
    made = operations(client, "1234567890", payload(everything, "google_ads"))
    campaign = made[1].campaign_operation.create
    assert campaign.status == client.enums.CampaignStatusEnum.PAUSED
    assert len(made) > 20


def test_calls_are_limited_and_retried() -> None:
    answers = iter([httpx.Response(503), httpx.Response(200, json={"ok": True})])
    http = Http(max_calls=2, gap=0, transport=httpx.MockTransport(lambda _: next(answers)))
    assert asyncio.run(http.post("https://x.example/a", {}, {})) == {"ok": True}
    with pytest.raises(BudgetError):
        asyncio.run(http.post("https://x.example/a", {}, {}))


def test_firecrawl_without_a_key_says_what_to_do() -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(401, json={}))
    with pytest.raises(CallError, match="FIRECRAWL_API_KEY"):
        asyncio.run(services.Firecrawl(Http(gap=0, transport=transport)).search("zinc", 3))


def test_cited_addresses_lose_their_tracking_codes() -> None:
    answer = services._answer("x", "text", ["https://a.example/p?subscriber=42#top"])
    assert answer.urls == ["https://a.example/p"]


# --- dashboard service ----------------------------------------------------------------


@pytest.fixture
def web(everything: config.Settings) -> Iterator[TestClient]:
    origin = "http://127.0.0.1:8095"
    app = hitl_ui.create_app(everything, "key")
    with TestClient(app, base_url=origin, headers={"origin": origin}) as client:
        client.auth = ("Sam", "key")
        yield client


def test_the_dashboard_needs_the_key(web: TestClient) -> None:
    assert web.get("/api/assets", auth=("Sam", "wrong")).status_code == 401
    assert web.get("/api/assets", auth=("", "key")).status_code == 401
    assert web.get("/feeds/llms.txt", auth=("", "")).status_code == 200


def test_another_site_cannot_approve(web: TestClient) -> None:
    number = web.get("/api/assets").json()[0]["id"]
    path = f"/api/assets/{number}/approve"
    assert web.post(path, json={}, headers={"origin": "https://bad.example"}).status_code == 403
    assert web.post(path, content="{}", headers={"content-type": "text/plain"}).status_code == 403


def test_approving_through_the_dashboard_logs_the_name(web: TestClient) -> None:
    number = web.get("/api/assets").json()[0]["id"]
    assert web.post(f"/api/assets/{number}/approve", json={}).json() == {"ok": True}
    assert web.get("/api/log").json()["rows"][0]["actor"] == "Sam"
    assert web.post(f"/api/assets/{number}/approve", json={}).status_code == 409


def test_a_person_can_ask_for_a_new_draft(web: TestClient) -> None:
    number = web.get("/api/assets").json()[0]["id"]
    note = {"text": "Make the first line shorter."}
    assert web.post(f"/api/assets/{number}/regenerate", json=note).status_code == 200
    assert web.get(f"/api/assets/{number}").json()["status"] == "pending_hitl"


def test_the_run_form_accepts_only_known_options(web: TestClient) -> None:
    bad = {"program": "feeds", "sku": "ALL", "options": {"feed": "/etc/passwd"}}
    assert web.post("/api/run", json=bad).status_code == 409
    assert web.post("/api/run", json={"program": "feeds", "sku": "--help"}).status_code == 422


def test_pages_have_data_for_every_view(web: TestClient) -> None:
    overview = web.get("/api/overview").json()
    assert overview["mode"] == "demo"
    assert overview["log_intact"]
    product = web.get("/api/products/EXN-CRE-300").json()
    assert product["projected"]["overall"] > product["ours"]["overall"]
    assert product["gaps"]
    assert web.get("/api/visibility").json()["sources"]
    task = web.get("/api/actions").json()[0]
    assert web.post(f"/api/actions/{task['id']}/dismissed", json={}).status_code == 200


# --- progress over several weeks ------------------------------------------------------


@pytest.fixture
def clock() -> Iterator[None]:
    yield
    db.pretend(timedelta(0))


def test_a_run_without_a_file_keeps_the_last_inventory(place: config.Settings) -> None:
    winter = str(SUITE / "data" / "winter_inventory.csv")
    assert aeo.main(["--feed", winter, "--only", "audit", "--limit-skus", "1"]) == 0
    assert feeds.main(["--sku", "EXN-ZIN-100"]) == 0
    with db.session(db.migrate(place)) as s:
        top = {p.sku for p in ingest.top(s)}
    assert "EXN-ZIN-100" in top
    assert "EXN-TUR-060" not in top


def test_the_score_rises_after_a_page_is_posted(web: TestClient, clock: None) -> None:
    (page,) = [a for a in web.get("/api/assets").json() if a["channel"] == "pdp"]
    for step in ("approve", "export", "posted"):
        assert web.post(f"/api/assets/{page['id']}/{step}", json={}).status_code == 200, step
    db.pretend(timedelta(weeks=-1))
    assert aeo.main(["--sku", "EXN-CRE-300", "--only", "audit"]) == 0
    before, after = web.get("/api/products/EXN-CRE-300").json()["progress"]
    assert after["ours"] > before["ours"] + 20
    assert after["leader"] == pytest.approx(before["leader"], abs=1)


def test_a_judges_doubt_waits_for_a_person(place: config.Settings) -> None:
    assert aeo.main(["--sku", "EXN-ASH-060", "--channels", "blog"]) == 0
    number = assets(place)["aeo", "blog"]
    engine = db.migrate(place)
    with pytest.raises(WorkError, match="Write why"):
        queue.approve(engine, number, "Sam")
    queue.approve(engine, number, "Sam", reason="It describes normal stress.")
    assert status(place, number) == "approved"


def test_the_dashboard_shows_no_private_folder(web: TestClient) -> None:
    number = web.get("/api/assets").json()[0]["id"]
    web.post(f"/api/assets/{number}/approve", json={})
    web.post(f"/api/assets/{number}/export", json={})
    folders = [t["folder"] for t in web.get(f"/api/assets/{number}").json()["targets"]]
    assert any(f.startswith("out/demo/") for f in folders), folders
