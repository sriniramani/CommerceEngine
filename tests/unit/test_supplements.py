"""The supplement inventory, the finder, the label store and the Amazon lookup."""

import json
import sqlite3
import zipfile
from datetime import date

import httpx
import numpy as np
import pytest

from evals.supplements import run
from src import basket
from src.products import get_products
from src.publisher import amazon
from src.supplements import build, claims, details, finder, label_store, models, updates
from src.supplements.models import get_guide, get_inventory
from src.voice import shop


def test_inventory_has_1024_unique_real_records():
    products = get_inventory().products
    assert len(products) == 1024
    assert len({p.sku for p in products}) == len({p.barcode for p in products}) == 1024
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


@pytest.mark.parametrize(
    ("rows", "mg"),
    [
        ([("Magnesium", "60", "14"), ("Magnesium Glycinate", "400", "")], 60),
        ([("Magnesium Glycinate", "400", ""), ("Magnesium", "60", "14")], 60),
        ([("Magnesium", "400", "95"), ("Magnesium Citrate", "4000", "")], 400),
        ([("Magnesium", "200", "48"), ("Magnesium", "360", "86")], 360),
        # Anything less clear keeps the larger number.
        ([("Magnesium", "60", ""), ("Magnesium Glycinate", "400", "")], 400),
        ([("Magnesium", "", "14"), ("Magnesium Glycinate", "400", "")], 400),
        ([("Magnesium (from Oxide)", "60", "14"), ("Magnesium Glycinate", "400", "")], 400),
        ([("Magnesium Glycinate", "400", "")], 400),
    ],
)
def test_the_limit_counts_the_nutrient_not_its_compound(rows, mg):
    items = [build.LabelIngredient(name=n, amount=a, unit="mg", daily_value=d) for n, a, d in rows]
    p = get_inventory().products[0].model_copy(update={"ingredients": items})
    assert get_guide().amounts(p) == {"Magnesium": mg}
    assert bool(get_guide().over_limit(p)) is (mg > 350)


def test_real_labels_read_as_the_nutrient():
    guide, inventory = get_guide(), get_inventory()
    freed = "0014 0015 0061 0062 0063 0064 0065 0066 0090 0098 0621 0643".split()
    assert not [s for s in freed if guide.over_limit(inventory.get(f"SUP-{s}"))]
    assert guide.amounts(inventory.get("SUP-0064")) == {"Magnesium": 60}
    assert guide.over_limit(inventory.get("SUP-0644")) == ["Magnesium"]  # 400 mg of its own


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
                     "match_supplements_to_need", "get_amazon_listing",
                     "get_fda_updates", "check_together", "find_cheaper_match",
                     "ask_supplement_graph", "ask_nutrition_textbook",
                     "make_nutrition_plan", "search_official_pages"}  # fmt: skip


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


# -- FDA updates --

LIST = """Showing 1 to 2 of 2 entries
| Date | Brand |
| 12/01/2026 | [Acme](https://www.fda.gov/a) | Zinc 50 mg Capsules | Dietary Supplements | Lead |  |
| 11/30/2026 | [Cakes](https://www.fda.gov/b) | Cake | Food & Beverages | Undeclared egg |  |
"""


def test_recall_list_keeps_supplements_and_refuses_a_partial_list():
    (only,) = updates.recall_rows(LIST)
    assert (only.date, only.brand, only.reason) == ("2026-12-01", "Acme", "Lead")
    with pytest.raises(updates.UpdateError, match="incomplete"):
        updates.recall_rows(LIST.replace("of 2 entries", "of 3 entries"))


def test_warning_list_must_reach_back_far_enough():
    row = "| 12/01/2026 | [Zap may be harmful due to hidden ingredient](https://www.fda.gov/z) |\n"
    whole = "Showing 1 to 1 of 1 entries\n" + row
    assert len(updates.warning_rows(whole, date(2026, 1, 1))) == 1
    with pytest.raises(updates.UpdateError):
        updates.warning_rows(whole.replace("of 1", "of 90"), date(2026, 1, 1))


def test_only_real_barcodes_are_read():
    page = "UPC 0 36000 29145 2, lot 123456789013, call 1-800-555-0199"
    assert updates.barcodes(page) == ["36000291452"]


def test_a_recalled_product_is_matched_and_never_offered():
    p = finder._checkable()[0]
    recall = updates.Recall(date="2026-12-01", brand=p.brand, product=p.name, reason="x", url="u")
    code = recall.model_copy(update={"brand": "?", "product": "?", "barcodes": [p.barcode]})
    for r in (recall, code):
        assert p.sku in {m.sku for m in updates.match([r], [p])}
    with updates.pretend_recall([p.sku]):
        assert p.sku not in {o.sku for o in finder.find(p.name, use_model=False).offers}
        assert p.sku not in {q.sku for q in get_products().offered}
        item = shop.Shop().items[p.sku]
        assert item.blocked and not item.in_stock
        assert basket.check([p.sku]).verdict == "stop"
    assert not get_products().get(p.sku).blocked


def test_a_product_the_fda_warned_about_is_never_offered():
    found = finder.find("Is Ismerely Mire-X good for my joints?", use_model=False)
    assert found.status == "refer" and not found.offers and "fda.gov" in found.text


def test_updates_come_only_from_the_fda(tmp_path):
    pytest.importorskip("firecrawl")
    with pytest.raises(updates.UpdateError, match="Not an FDA page"):
        updates.reader(tmp_path)("https://www.fda.gov.example.com/", False)


def test_a_store_page_gives_its_rating_and_california_warning():
    page = details.read_page(
        '<script>{"aggregateRating": {"ratingValue": "4.4", "reviewCount": 9}}</script>'
        '<script>{"aggregateRating": {"ratingValue": 4.76, "reviewCount": 45}}</script>'
        "<p>Tested. Specific Warning for Unflavored (1 LB). ⚠️ WARNING: Consuming this product can "
        "expose you to chemicals including lead, which is known to the State of California to "
        "cause cancer and birth defects or other reproductive harm. For more, go on.</p>"
    )
    assert (page.rating, page.reviews) == (4.8, 45)  # the larger total is the newer one
    assert page.warning.startswith("Specific Warning for Unflavored (1 LB). WARNING: Consuming")
    assert page.warning.endswith("reproductive harm.")


@pytest.mark.parametrize(
    "source",
    ['{"aggregateRating": {"ratingValue": "0", "reviewCount": "0"}}', "<p>No reviews yet</p>",
     "<footer>Prop. 65</footer>", "<p>Our lead limit is below California Proposition 65</p>"],
)  # fmt: skip
def test_no_rating_or_warning_is_made_up(source):
    assert details.read_page(source) == details.Page()


def _with_gaps():
    return get_inventory().products[0].model_copy(
        update={"form": "", "size": "90 Caplets", "serving_size": "1 Caplet", "precautions": "",
                "other_ingredients": "", "suggested_use": "NIH's words", "barcode": "743715009103"}
    )  # fmt: skip


def test_gaps_are_filled_only_from_the_page_of_that_item():
    text = (
        "Directions\n\nTake ten daily.\n\nCaution / Warning\n\nFor adults only.\n\nUPC\n\n"
        "| 743715009103 |"
    )
    filled = details.fill(_with_gaps(), None, text, "2026-12-30")
    assert filled.form == "Caplet" and filled.precautions == "For adults only."
    assert filled.suggested_use == "NIH's words"  # never replaced
    assert filled.not_stated == ["other_ingredients"]
    assert filled.filled["precautions"] == "store page, 2026-12-30"
    other = details.fill(_with_gaps(), None, text.replace("743715009103", "1"), "2026-12-30")
    assert other.precautions == "" and other.not_stated == []  # not known, so not claimed


@pytest.mark.parametrize(
    ("name", "page", "same"),
    [
        ("Lactoferrin 250 mg", "Spermidine Supplement | One Bottle", False),
        ("Goodbye Stress Berry Verbena", "Sleep Blackberry Zen | 60 Serving Pouch", False),
        ("AM Formula", "AM/PM Menopause Formula | 60 tablets", False),
        ("Organic Wheat Grass", "ORGANIC WHEATGRASS POWDER", True),
        ("MK-7 90 mcg", "MK-7 - 90mcg | 60ct", True),
        ("Vitamin A 3000 mcg", "Vitamin A", True),
    ],
)
def test_a_wrong_barcode_in_a_store_is_noticed(name, page, same):
    assert build.same_item(name, "Brand", page) is same


def test_a_missing_amount_is_said_plainly():
    assert models.LabelIngredient(name="Iron", unit="mg").text == "Iron (amount not listed)"


def test_size_says_what_the_price_buys():
    assert build.pack_size("100 Softgels", "D3 (2-Pack) | Default") == "2 packs of 100 Softgels"
    assert build.pack_size("60 Capsules", "EPS | 30ct") == "30 Capsules"
    assert build.pack_size("8 Ounces; 227 Grams", "Powder | 60 ct") == "8 Ounces; 227 Grams"


def test_every_gap_has_a_source_or_is_marked():
    for p in get_inventory().products:
        assert set(p.filled) <= set(details.GAPS) and set(p.not_stated) <= set(details.GAPS)
        assert not any(getattr(p, f) for f in p.not_stated)
        assert all(getattr(p, f) for f in p.filled)
        assert (p.rating is None) == (p.reviews == 0)
        assert p.form and p.sku not in {"SUP-0055", "SUP-0351", "SUP-0746"}
