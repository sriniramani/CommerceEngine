"""The commerce publisher: honest gaps, a strict critic, and a guarded Amazon write."""

import json
from datetime import date
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from src.catalog.store import get_catalog
from src.publisher import amazon, audit, pipeline, zones
from src.publisher.items import (
    MOCK_NEED,
    MarketIntel,
    SellerInfo,
    UnknownItemError,
    load_items,
    mock_gtin,
)
from src.safety.registry import get_registry

ITEMS = ["1344", "1004", "2033", "1095"]
FULL = {
    "may_sell": True, "price_cents": 1000, "cost_cents": 400, "fee_cents": 250,
    "conversion_rate": 0.1, "gtin": "036000291452", "brand": "Testco", "asin": "B000000001",
    "product_type": "PAIN_RELIEVER", "image_url": "https://example.com/1004.jpg",
    "availability": "in_stock",
}  # fmt: skip


@pytest.fixture(scope="module")
def registry():
    return get_registry(get_catalog())


@pytest.fixture(scope="module")
def bare(registry):
    return pipeline.run(ITEMS, registry)


@pytest.fixture(scope="module")
def ready(registry):
    seller = {"1004": SellerInfo(**FULL)}
    return pipeline.run(["1004"], registry, seller=seller, site="https://example.com")


def rows(kit, name):
    return {r["item"]: r for r in json.loads(kit.files[f"channels/{name}.json"])["items"]}


class FakeAmazon:
    def __init__(self, issues=()):
        self.issues, self.sent = list(issues), []

    def intel(self, asin):
        return MarketIntel(source="test", as_of=date(2026, 1, 1), asin=asin, buy_box_cents=899)

    def validate(self, sku, payload):
        return self.issues

    def submit(self, sku, payload):
        self.sent.append(sku)
        return "ACCEPTED"


def test_gaps_are_named_not_filled(bare):
    assert bare.status == "HELD" and not bare.listings and not bare.approval_code
    assert all(r["ready"] == 0 for r in bare.readiness)
    assert {m["status"] for m in bare.market.values()} == {"UNAVAILABLE"}
    everything = "".join(bare.files.values())
    assert not any(w in everything for w in ("aggregateRating", '"gtin": "', "identifier_exists"))
    assert all(r["status"] == "BLOCKED" for r in rows(bare, "ads").values())
    assert all(r["draft"]["availability"] == "unknown" for r in rows(bare, "acp_feed").values())


def test_warnings_follow_the_item_into_every_channel(bare, registry):
    (item,) = load_items(["1095"], registry)
    assert len(item.warnings) == 2
    for path in ("google_merchant", "acp_feed", "walmart", "target_plus", "shopify"):
        assert all(w in rows(bare, path)["1095"]["draft"]["description"] for w in item.warnings)
    assert "WARNING" not in json.dumps(rows(bare, "acp_feed")["1004"])


def test_plan_price_stays_off_marketplaces(bare):
    for name in ("amazon", "walmart", "target_plus", "shopify"):
        assert "$" not in bare.files[f"channels/{name}.json"]
    assert rows(bare, "google_merchant")["1004"]["draft"]["price"] == "6.00 USD"


def test_agents_can_never_check_out(ready):
    draft = rows(ready, "acp_feed")["1004"]["draft"]
    assert draft["is_eligible_search"] is True and draft["is_eligible_checkout"] is False
    ucp = json.loads(ready.files["channels/ucp_profile.json"])["ucp"]
    assert ucp["services"] == {} and ucp["payment_handlers"] == {}


def test_page_and_structured_data_agree(ready):
    assert ready.status == "HELD", ready.problems
    page = ready.files["items/1004.html"]
    node = json.loads(audit._SCRIPT.search(page)[1])["@graph"][0]
    assert node["offers"]["price"] == "6.00" and node["gtin"] == FULL["gtin"]
    assert '<link rel="canonical" href="https://example.com/items/1004.html">' in page


@pytest.mark.parametrize(
    ("path", "old", "new", "expect"),
    [
        ("items/1095.html", "<strong>WARNING:</strong>", "", "must show"),
        ("items/1004.html", '<p class="price">$6.00', '<p class="price">$5.00', "price"),
        ("items/1004.html", '"price": "6.00"', '"price": "5.00"', "differs"),
        ("items/1004.html", '"sku": "1004"', '"sku": "1004", "aggregateRating": 5', "ratings"),
        ("items/1004.html", '"name": "Ibuprofen', '"name": "Super Ibuprofen', "not on the page"),
        ("items/1004.html", '"@graph"', '"graph"', "structured data"),
        ("items/1004.html", 'name="description" content="', 'name="description" content="Best ',
         "Superlatives"),
        ("items/1095.html", "Material ID: pending", "Material ID: 1", "Material ID"),
        ("channels/creators.json", "#ad Paid partnership with HealthSpring.", "", "disclosure"),
        ("channels/creators.json", '"Strength: 200 mg."', '"Cures headaches."', "medical claim"),
        ("channels/walmart.json", '"ready": false', '"ready": true', "marked ready"),
        ("channels/acp_feed.json", '"is_eligible_checkout": false', '"is_eligible_checkout": true',
         "AI agents"),
        ("channels/google_merchant.json", "6.00 USD", "4.00 USD", "price differs"),
        ("channels/google_merchant.json", "WARNING: ", "", "is missing"),
        ("channels/answer_engines.json", "WARNING: ", "", "warning is missing"),
        ("channels/shopify.json", '"item": "1004"', '"item": "1005"', "asked for"),
        ("channels/ucp_profile.json", '"services": {}', '"services": {"x": []}', "service"),
        ("index.html", "$6.00", "$5.99", "index page"),
        ("index.html", '"name": "Ibuprofen', '"name": "X Ibuprofen', "index page"),
        ("jsonld_graph.json", '"price": "6.00"', '"price": "1.00"', "combined"),
    ],
)  # fmt: skip
def test_the_critic_catches_a_changed_file(bare, registry, path, old, new, expect):
    assert old in bare.files[path]
    changed = {**bare.files, path: bare.files[path].replace(old, new)}
    problems = audit.review(changed, load_items(ITEMS, registry), registry.catalog)
    assert any(expect in p for p in problems), problems


def test_ads_keep_the_profit_floor(registry):
    def plan(**change):
        seller = {"1004": SellerInfo(**{**FULL, **change})}
        (item,) = load_items(["1004"], registry, seller)
        return item, zones.ad_plan(item)

    # $10.00 - $4.00 cost - $2.50 fees - $1.50 floor leaves $2.00 an order, 20 cents a click.
    item, good = plan()
    assert (good["max_ad_cost_per_order_cents"], good["max_cost_per_click_cents"]) == (200, 20)
    assert not audit._ads(good, item)
    assert audit._ads({**good, "max_cost_per_click_cents": 21}, item)
    assert plan(cost_cents=700)[1]["status"] == "BLOCKED"
    assert "your cost" in plan(cost_cents=None)[1]["reason"]


def test_supplied_keywords_are_screened(registry):
    market = {
        "1004": MarketIntel(
            source="export", as_of=date(2026, 1, 1), top_keywords=["ibuprofen 200", "best cure"]
        )
    }
    kit = pipeline.run(["1004"], registry, market=market)
    assert kit.status == "HELD"
    words = rows(kit, "ads")["1004"]["keywords"]
    assert "ibuprofen 200" in words and "best cure" not in words


def test_a_bad_writer_fails_the_kit(registry):
    from dataclasses import replace

    from src.publisher import content

    def boast(item, catalog):
        return replace(content.write(item, catalog), bullets=["Guaranteed to work."])

    kit = pipeline.run(["1004"], registry, seller={"1004": SellerInfo(**FULL)}, write=boast)
    assert kit.status == "FAILED" and not kit.listings and not kit.approval_code


def test_amazon_write_needs_a_name_and_the_exact_code(ready):
    api, log = FakeAmazon(), pipeline.Trail()
    for code, name in (("", "Pat Lee"), ("0" * 16, "Pat Lee"), (ready.approval_code, " ")):
        with pytest.raises(amazon.NotApprovedError):
            pipeline.publish_to_amazon(ready, api, code, name, log)
    changed = ready.model_copy(deep=True)
    changed.listings["1004"]["attributes"]["brand"][0]["value"] = "Other"
    with pytest.raises(amazon.NotApprovedError):
        pipeline.publish_to_amazon(changed, api, ready.approval_code, "Pat Lee", log)
    failed = ready.model_copy(update={"status": "FAILED"})
    with pytest.raises(amazon.NotApprovedError):
        pipeline.publish_to_amazon(failed, api, ready.approval_code, "Pat Lee", log)
    assert not api.sent and [e["verdict"] for e in log.events] == ["REFUSED"] * 5
    sent = pipeline.publish_to_amazon(ready, api, ready.approval_code, "Pat Lee", log)
    assert sent == {"1004": "ACCEPTED"} and api.sent == ["1004"]


def test_one_invalid_listing_stops_the_write(ready):
    api = FakeAmazon(issues=["Missing NDC"])
    with pytest.raises(amazon.AmazonError, match="Nothing was sent"):
        amazon.send(ready.listings, api, ready.approval_code, "Pat Lee")
    assert not api.sent


def test_changing_the_log_shows():
    trail = pipeline.Trail()
    trail("a", "one")
    trail("b", "two", "HELD", n=1)
    assert pipeline.Trail.intact(trail.events)
    trail.events[0]["event"] = "other"
    assert not pipeline.Trail.intact(trail.events)


def test_seller_facts_are_checked(registry):
    for bad in ({"gtin": "036000291453"}, {"gtin": "12"}, {"page_url": "http://x"}, {"cost": 1}):
        with pytest.raises(ValidationError):
            SellerInfo(**bad)
    with pytest.raises(UnknownItemError):
        load_items(["1004"], registry, {"9999": SellerInfo()})


@pytest.fixture
def login(monkeypatch):
    for name in amazon._KEYS:
        monkeypatch.setenv(name, "secret-value")
    monkeypatch.delenv("SP_API_MARKETPLACE_ID", raising=False)


def test_mock_barcodes_are_marked_and_never_ready(registry):
    # Even with everything else in place, a mock can't become a sale.
    seller = {"1004": SellerInfo(**{**FULL, "gtin": None})}
    kit = pipeline.run(["1004", "1095"], registry, seller=seller, mock_barcodes=True)
    assert kit.status == "HELD" and not kit.listings and not kit.approval_code
    for name in ("amazon", "walmart", "google_merchant", "acp_feed"):
        for row in rows(kit, name).values():
            assert row["mock_values"] and not row["ready"] and MOCK_NEED in row["missing"]
    code = rows(kit, "walmart")["1095"]["draft"]["barcode"]
    assert code.startswith("952") and len(code) == 13 and code == mock_gtin("1095")
    assert code not in kit.files["items/1095.html"] + kit.files["jsonld_graph.json"]
    assert not rows(kit, "acp_feed")["1004"]["draft"]["is_eligible_search"]
    # Typed in by hand it is still a mock, and a real barcode is never replaced.
    assert SellerInfo(gtin=code).mock and SellerInfo(gtin="0" + code).mock
    assert SellerInfo(gtin=code, mock=False).mock
    assert SellerInfo(gtin=FULL["gtin"]).with_mock_gtin("1004").gtin == FULL["gtin"]


def test_demo_data_fills_every_gap_and_still_cannot_sell(registry):
    kit = pipeline.run(ITEMS, registry, demo_data=True)
    assert kit.status == "HELD", kit.problems
    assert all(r["missing"] == [MOCK_NEED] and r["ready"] == 0 for r in kit.readiness)
    assert not kit.listings and not kit.approval_code
    assert all(r["status"] == "DRAFT" for r in rows(kit, "ads").values())
    assert all(m["simulated"] and len(m["competitors"]) == 3 for m in kit.market.values())
    pages = "".join(v for k, v in kit.files.items() if k.endswith(".html") or "jsonld" in k)
    assert not any(w in pages for w in ("Example Brand", "example.com", "Competitor", "InStock"))
    assert pipeline.run(ITEMS, registry, demo_data=True).files == kit.files
    # A fact the seller gave is kept.
    given = {"1004": SellerInfo(price_cents=1234)}
    kit = pipeline.run(["1004"], registry, seller=given, demo_data=True)
    assert kit.market["1004"]["our_price_cents"] == 1234


def test_demo_data_works_for_the_whole_catalog(registry):
    from src.publisher import demo

    for p in registry.catalog.products:
        facts = demo.seller(p, SellerInfo())
        assert facts.cost_cents + facts.fee_cents < facts.price_cents
        assert SellerInfo(**facts.model_dump()).mock and demo.market(p, facts.price_cents).simulated


def test_demo_data_and_a_live_run_do_not_mix():
    with pytest.raises(SystemExit):
        pipeline.main(["--demo", "--live"])


def test_the_critic_catches_an_unmarked_mock(registry):
    kit = pipeline.run(["1004"], registry, mock_barcodes=True)
    items = load_items(["1004"], registry, mock_barcodes=True)
    for path in ("channels/walmart.json", "channels/ads.json"):
        text = kit.files[path].replace('"mock_values": true', '"mock_values": false')
        problems = audit.review({**kit.files, path: text}, items, registry.catalog)
        assert any("mock" in p for p in problems), path


def test_the_sample_csv_runs_from_the_command_line(tmp_path, capsys):
    sample = Path(__file__).parents[2] / "data" / "sample_catalog.csv"
    out = tmp_path / "out"
    args = ["--input", str(sample), "--brand", "Demo Seller", "--mock-barcodes"]
    assert pipeline.main([*args, "--output", str(out)]) == 0
    ads = json.loads((out / "channels" / "ads.json").read_text(encoding="utf-8"))["items"]
    assert [r["item"] for r in ads] == ITEMS
    assert all(r["status"] == "DRAFT" and r["mock_values"] for r in ads)
    feed = json.loads((out / "channels" / "acp_feed.json").read_text(encoding="utf-8"))["items"]
    assert {r["draft"]["seller_name"] for r in feed} == {"Demo Seller"}
    twice = tmp_path / "twice.csv"
    twice.write_text("item_number\n1004\n1004\n")
    assert pipeline.main(["--input", str(twice), "--output", str(out)]) == 2


def test_no_login_means_no_live_run(monkeypatch, capsys, tmp_path):
    for name in amazon._KEYS:
        monkeypatch.delenv(name, raising=False)
    assert pipeline.main(["--live", "--output", str(tmp_path)]) == 2
    assert "SP_API_CLIENT_ID" in capsys.readouterr().err and not list(tmp_path.iterdir())


def test_reads_and_previews_use_the_documented_calls(login):
    seen = []

    def answer(request):
        seen.append((request.method, request.url.path, request.url.params.get("mode")))
        if request.url.path == "/auth/o2/token":
            return httpx.Response(200, json={"access_token": "t"})
        if request.url.path.startswith("/batches"):
            price = {"amount": 7.99, "currencyCode": "USD"}
            low = {"amount": 7.49, "currencyCode": "USD"}
            body = {
                "featuredBuyingOptions": [{"segmentedFeaturedOffers": [{"listingPrice": price}]}],
                "lowestPricedOffers": [
                    {"offers": [{"listingPrice": low, "fulfillmentType": "AFN"}]}
                ],
            }
            return httpx.Response(200, json={"responses": [{"body": body}]})
        if request.url.path.startswith("/catalog"):
            ranks = [{"displayGroupRanks": [{"title": "Health", "rank": 12}]}]
            return httpx.Response(200, json={"salesRanks": ranks})
        issue = {"severity": "ERROR", "message": "Bad title"}
        return httpx.Response(200, json={"status": "INVALID", "issues": [issue]})

    api = amazon.SellingPartnerApi(httpx.MockTransport(answer))
    found = api.intel("B000000001")
    assert (found.buy_box_cents, found.lowest_fba_cents, found.best_seller_rank) == (799, 749, 12)
    assert found.review_score is None  # Amazon's price and catalog calls don't give one
    assert api.validate("1004", {}) == ["Bad title"]
    listing = "/listings/2021-08-01/items/secret-value/1004"
    assert seen[-1] == ("PUT", listing, "VALIDATION_PREVIEW")


def test_errors_never_show_the_login(login):
    api = amazon.SellingPartnerApi(httpx.MockTransport(lambda r: httpx.Response(403)))
    with pytest.raises(amazon.AmazonError) as e:
        api.intel("B000000001")
    assert "403" in str(e.value) and "secret-value" not in str(e.value)


def test_command_line_draft_then_approved_write(tmp_path, capsys):
    facts = tmp_path / "seller.json"
    facts.write_text(json.dumps({"1004": FULL}))
    api, out = FakeAmazon(), tmp_path / "out"
    base = ["--items", "1004", "--input", str(facts), "--output", str(out)]
    assert pipeline.main([*base, "--live"], api) == 0 and not api.sent
    report = json.loads((out / "amazon_mcp_orchestration.json").read_text())
    assert report["market"]["1004"]["our_price_minus"] == {"buy_box": 101}
    code = report["amazon"]["approval_code"]
    write = [*base, "--live", "--approved-by", "Pat Lee", "--approve-amazon-writes"]
    assert pipeline.main([*write, "wrong"], api) == 1 and not api.sent
    assert pipeline.main([*write, code], api) == 0 and api.sent == ["1004"]
    report = json.loads((out / "amazon_mcp_orchestration.json").read_text())
    assert report["audit_log"][-1]["verdict"] == "SENT"
    assert pipeline.Trail.intact(report["audit_log"])
    assert (out / "images" / "1004.jpg").exists()
