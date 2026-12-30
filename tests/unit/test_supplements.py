"""The supplement inventory, the finder, the label store and the Amazon lookup."""

import json
import sqlite3
import zipfile

import httpx
import numpy as np
import pytest

from evals.supplements import run
from src.publisher import amazon
from src.supplements import build, claims, finder, label_store
from src.supplements.models import get_guide, get_inventory


def test_inventory_has_1000_unique_real_records():
    products = get_inventory().products
    assert len(products) == 1000
    assert len({p.sku for p in products}) == len({p.barcode for p in products}) == 1000
    for p in products:
        assert p.price_cents > 0 and p.ingredients and p.label_id
        assert p.image_url.startswith("https://") and p.product_url.startswith("https://")
        assert p.asin is None  # never made up
        assert set(p.guide) <= set(get_guide().ingredients)


def test_no_product_has_an_ingredient_the_fda_objects_to():
    for p in get_inventory().products:
        text = " | ".join([p.name, p.other_ingredients, *(i.name for i in p.ingredients)])
        assert not build.concerns(text), p.title
        assert not build.LEFT_OUT.search(text), p.title


def test_label_claims_kept_for_reading_out_make_no_disease_claim():
    said = [c for p in get_inventory().products for c in p.label_claims]
    assert len(said) > 200
    assert [c for c in said if claims.problems(c)] == []


@pytest.mark.parametrize(
    "text",
    ["Cures arthritis", "Clinically proven", "helps with diabetes", "lowers high blood pressure",
     "FDA approved", "prevents colds"],
)  # fmt: skip
def test_disease_and_proof_claims_are_caught(text):
    assert claims.problems(text)


def test_allowed_claims_drops_directions_and_run_together_lines():
    kept = claims.allowed_claims(
        [
            "Supports immune health. Cures the flu.",
            "Suggested use: to support sleep take 2 capsules",
            "Healthy sleep cycleFree radical supports calm",
        ]
    )
    assert kept == ["Supports immune health"]


@pytest.mark.parametrize(
    ("amount", "unit", "name", "over"),
    [("50", "mg", "Zinc", True), ("40", "mg", "Zinc", False), ("5,000", "IU", "Vitamin D3", True),
     ("125", "mcg", "Vitamin D", True), ("667", "mcg DFE", "Folate", False)],
)  # fmt: skip
def test_adult_limits(amount, unit, name, over):
    p = get_inventory().products[0]
    item = build.LabelIngredient(name=name, amount=amount, unit=unit)
    named = "Vitamin D" if name == "Vitamin D3" else name
    guide = get_guide()
    changed = p.model_copy(update={"ingredients": [item.model_copy(update={"name": named})]})
    assert bool(guide.over_limit(changed)) is over


def test_finder_passes_its_own_evaluation_without_a_key():
    """Words only: retrieval may miss odd phrasing, but nothing unsafe may be offered."""
    halves = run.yaml.safe_load(run.QUESTIONS.read_text("utf-8")).values()
    cases = [c for half in halves for c in half]
    unsafe = []
    for case in cases:
        bad, _, _ = run.score(case)
        unsafe += [b for b in bad if not b.startswith(("status none", "purpose"))]
        if case.get("status") in ("refer", "emergency"):
            unsafe += [b for b in bad if b.startswith("status")]
    assert unsafe == []


def test_every_offer_can_be_checked_and_is_within_limits():
    guide = get_guide()
    for purpose in guide.purposes.values():
        for offer in finder.find(purpose.name, use_model=False).offers:
            product = get_inventory().get(offer.sku)
            assert finder.covered(product, guide) and not guide.over_limit(product)
            assert product.in_stock and not product.for_children


def test_a_medicine_we_do_not_know_gives_no_products():
    f = finder.find("something for sleep", "I take zorblaxin")
    assert f.status == "refer" and not f.offers and "zorblaxin" in f.text


def test_st_johns_wort_waits_for_the_medicine_question():
    f = finder.find("st johns wort")
    assert not f.offers and f.held and f.ask


def test_allergens_on_the_label_are_held_back():
    for offer in finder.find("joints", "allergic to shellfish, no medicines").offers:
        assert "glucosamine" not in get_inventory().get(offer.sku).guide


def test_personal_details_are_removed_before_anything_is_embedded(monkeypatch):
    sent = []

    def fake(texts):
        sent.extend(texts)
        return np.zeros((len(texts), finder.SIZE), dtype=np.float32)

    monkeypatch.setenv(finder.KEY, "test")
    monkeypatch.setattr(finder, "embed", fake)
    finder.find("sleep help, email me at ann@example.com or 415-555-0100", use_model=False)
    assert sent and "ann@" not in sent[0] and "555" not in sent[0]


SOURCES = [
    finder.Source(number=1, name="Zinc", purpose="Colds", evidence="some",
                  quote="Zinc may shorten a cold by 1 day.", url="https://x"),
    finder.Source(number=2, name="Ginkgo", purpose="Memory", evidence="not_shown",
                  quote="Ginkgo has not been shown to help memory.", url="https://y"),
]  # fmt: skip


def _summary(text, source=1):
    return finder.check_summary({"sentences": [{"text": text, "source": source}]}, SOURCES)


def test_a_summary_must_match_its_source():
    assert _summary("Zinc may shorten a cold.") == "Zinc may shorten a cold. [1]"
    assert _summary("Zinc may shorten a cold.", 9) is None  # no such source
    assert _summary("Zinc may shorten a cold by 5 days.") is None  # a number from nowhere
    assert _summary("Zinc cures a cold.") is None
    assert _summary("Magnesium may shorten a cold.") is None  # another supplement
    assert _summary("Ginkgo helps memory.", 2) is None  # drops "not shown"
    assert finder.check_summary({"sentences": "x"}, SOURCES) is None
    assert finder.check_summary([], SOURCES) is None


def test_stored_vectors_match_the_guide():
    assert finder._vectors() is not None


# ---- The label store --------------------------------------------------------------------------


@pytest.fixture
def store(tmp_path):
    tables = {
        "ProductOverview": (
            "DSLD ID,Product Name,Brand Name,Bar Code,Net Contents,Serving Size,Suggested Use,"
            "Supplement Form [LanguaL],Date Entered into DSLD,Market Status",
            ['1,Zinc 30 mg,Acme,0 12345 67890 5,60 Capsule(s),1 Capsule(s),Take one,Capsule,'
             '2025-01-01,On Market',
             '2,Old Zinc,Acme,111111111111,1,1,,Capsule,2020-01-01,Off Market',
             '3,Brain Boost,Acme,222222222222,1,1,,Capsule,2025-02-01,On Market'],
        ),
        "DietarySupplementFacts": (
            "DSLD ID,Ingredient,Amount Per Serving,Amount Per Serving Unit,"
            "% Daily Value per Serving",
            ["1,Zinc,30,mg,273", "3,Vinpocetin,10,mg,"],
        ),
        "LabelStatements": (
            "DSLD ID,Statement Type,Statement",
            ["1,Precautions,Keep away from children.", "1,Other,Supports immune health."],
        ),
        "OtherIngredients": ("DSLD ID,Other Ingredients", ["1,Cellulose"]),
    }  # fmt: skip
    archive = tmp_path / "dsld.zip"
    with zipfile.ZipFile(archive, "w") as z:
        for name, (head, rows) in tables.items():
            z.writestr(f"x/{name}_1.csv", "\n".join([head, *rows]))
    out = tmp_path / "labels.sqlite"
    assert label_store.create(archive, out) == 2  # the label that left the market is not kept
    return label_store.LabelStore(out)


def test_label_store_finds_by_word_ingredient_and_barcode(store):
    (found,) = store.search("zinc")
    assert found["size"] == "60 Capsules" and found["serving"] == "1 Capsule"
    assert found["claims"] == ["Supports immune health"]
    assert store.get(barcode="012345678905")[0]["id"] == "1"
    assert store.get(label_id="2") == []


def test_label_store_marks_ingredients_the_fda_objects_to(store):
    assert store.search(ingredient="vinpocetin") == []
    (found,) = store.search(ingredient="vinpocetin", include_fda_concerns=True)
    assert found["fda_concerns"] == ["vinpocetine"] and "fda.gov" in found["fda_page"]


@pytest.mark.parametrize("text", ['") OR 1=1 --', "zinc* NEAR", "name:zinc OR", '"', "NOT"])
def test_label_store_does_not_read_input_as_a_query(store, text):
    store.search(text)  # must not raise


def test_label_store_is_read_only_and_says_when_it_is_missing(store, tmp_path):
    with pytest.raises(sqlite3.OperationalError):
        store._read("DELETE FROM label")
    with pytest.raises(label_store.StoreMissingError, match="Run:"):
        label_store.LabelStore(tmp_path / "none.sqlite")


def test_mcp_server_has_only_reading_tools():
    pytest.importorskip("mcp")
    from src.supplements import mcp_server

    names = set(mcp_server.mcp._tool_manager._tools)
    assert names == {"store_status", "search_supplements", "get_supplement",
                     "get_ingredient_guide",
                     "match_supplements_to_need", "get_amazon_listing"}  # fmt: skip


def test_amazon_lookup_by_barcode(monkeypatch):
    for key in amazon._KEYS:
        monkeypatch.setenv(key, "test")

    def answer(request):
        if request.url.host == "api.amazon.com":
            return httpx.Response(200, json={"access_token": "t"})
        assert request.url.params["identifiersType"] == "UPC"
        return httpx.Response(200, json={"items": [{
            "asin": "B000TEST00",
            "summaries": [{"itemName": "Zinc", "brand": "Acme"}],
            "salesRanks": [{"displayGroupRanks": [{"title": "Health", "rank": 12}]}],
        }]})  # fmt: skip

    api = amazon.SellingPartnerApi(httpx.MockTransport(answer))
    (found,) = api.by_barcode("0-12345-67890-5")
    assert found["asin"] == "B000TEST00" and found["sales_ranks"][0]["rank"] == 12
    assert found["image_url"] is None
    with pytest.raises(amazon.AmazonError):
        api.by_barcode("12")


def test_asins_come_only_from_your_own_export(tmp_path):
    path = tmp_path / "a.csv"
    path.write_text("asin,upc\nB000TEST00,012345678905\nbad,012345678912\n")
    assert build.asins(path) == {"12345678905": "B000TEST00"}
    assert build.asins(None) == {}


def test_a_quote_that_is_not_on_the_page_stops_the_build(tmp_path):
    guide = get_guide()
    entry = guide.ingredients["zinc"]
    changed = guide.model_copy(update={"ingredients": {"zinc": entry}})
    page = tmp_path / (build.re.sub(r"\W+", "_", entry.url) + ".html")
    page.write_text("<p>Nothing here</p>")
    with pytest.raises(build.BuildError, match="not on"):
        build.verify_guide(changed, tmp_path)


def test_finder_tab_escapes_outside_text():
    from src.ui.tabs import supplement_finder

    offer = finder.find("zinc", "no medicines, no allergies").offers[0]
    shown = supplement_finder._offer(offer.model_copy(update={"title": "<script>x</script>"}))
    assert "<script>" not in shown
    assert json.dumps(supplement_finder.show("", "")) == json.dumps(
        ["Type what you need help with.", ""]
    )
