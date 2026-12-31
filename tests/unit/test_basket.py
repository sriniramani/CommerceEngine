"""The shared product list, the basket check, and the modules that use them."""

import json

import pytest

from src import basket
from src.catalog.store import get_catalog
from src.products import get_products, servings
from src.publisher import supplements as publisher
from src.publisher.items import SellerInfo, UnknownItemError
from src.publisher.pipeline import main as publish
from src.sales.agent import SalesAgent, SalesSession
from src.sales.grounding import supplement_context
from src.studio import supplement_guide
from src.supplements import finder
from src.supplements.market import get_market
from src.supplements.models import get_guide, get_inventory
from src.supplements.updates import pretend_recall
from src.ui.tabs.supplement_finder import cheaper
from src.voice.agent import Agent
from src.voice.shop import get_shop

MELATONIN, D3_HIGH, GINKGO, MAGNESIUM = "SUP-0253", "SUP-0021", "SUP-0201", "SUP-0003"


# ---- One list ---------------------------------------------------------------------------------


def test_every_product_is_in_one_list():
    items = get_products().items
    assert len(items) == len(get_inventory().products) + len(get_catalog().products)
    assert get_products().get("sup-0253").name == "Nutricost Melatonin 5 mg"
    assert items["1004"].allowance and not items[MELATONIN].allowance


@pytest.mark.parametrize("name", ["Vitamin D3", "Vitamin D-3", "Cholecalciferol", "Vitamin D"])
def test_every_name_for_vitamin_d_counts_toward_its_limit(name):
    assert get_guide().limited(name) == "Vitamin D"


def test_other_names_do_not_count():
    assert not get_guide().limited("Vitamin K2")
    assert not get_guide().limited("Folate")  # the limit is for folic acid only


def test_a_high_vitamin_d3_product_is_never_offered():
    assert "vitamin D" in get_products().get(D3_HIGH).blocked
    assert D3_HIGH not in {p.sku for p in finder._checkable()}


def test_catalog_strengths_are_read_only_when_clear():
    items = get_products().items
    assert items["1373"].amounts == {"Calcium": 600.0, "Vitamin D": pytest.approx(0.01)}
    assert items["1376"].amounts == {"Iron": None}  # 325 mg is the iron salt, not the iron
    assert items["1379"].amounts == {"Vitamin A": None}  # IU depends on the form


def test_no_childrens_product_is_offered_to_adults():
    words = {"kids", "kid", "children", "toddler", "infant"}
    for p in get_products().offered:
        assert not words & set(p.name.lower().replace("'s", "").split()), p.name


@pytest.mark.parametrize(
    ("size", "serving", "expected"),
    [("60 Vegetable Capsules", "2 Capsules", 30),
     ("12 packs of 10 Chewable Tablets", "1 Tablet", 120),
     ("8 Ounces; 227 Grams", "1 Gram [1 Scoop]", None), ("N/A", "1 Capsule", None)],
)  # fmt: skip
def test_servings(size, serving, expected):
    assert servings(size, serving) == expected


def test_cheaper_means_the_same_ingredient_and_a_similar_amount():
    products = get_products()
    this, found = products.get(MAGNESIUM), products.cheaper(MAGNESIUM)
    assert found
    for p in found:
        assert p.guide == this.guide and not p.blocked and p.in_stock
        assert p.price_cents / p.servings < this.price_cents / this.servings


# ---- The basket -------------------------------------------------------------------------------


def _kinds(*skus, about=""):
    found = basket.check(skus, about)
    return found.verdict, {p.kind for p in found.problems}


def test_two_products_can_go_over_a_limit_together():
    zinc = [p.sku for p in get_products().offered if (p.amounts.get("Zinc") or 0) > 20][:2]
    assert _kinds(zinc[0])[0] == "ok"
    verdict, kinds = _kinds(*zinc)
    assert verdict == "stop" and "limit" in kinds


def test_the_same_herb_twice_across_both_lists():
    assert _kinds(MELATONIN, "1879") == ("ask", {"twice"})


def test_a_supplement_next_to_a_medicine_quotes_nih():
    found = basket.check([GINKGO, "1004"])
    problem = next(p for p in found.problems if p.kind == "medicine")
    assert found.verdict == "ask" and "bleeding" in problem.quote and problem.url
    assert set(problem.skus) == {GINKGO, "1004"}


def test_what_the_person_says_counts():
    assert _kinds(GINKGO, about="warfarin") == ("ask", {"person"})
    assert _kinds(MELATONIN, about="I am pregnant")[0] == "stop"
    assert _kinds("1004", about="allergic to ibuprofen") == ("stop", {"allergy"})


def test_one_product_twice_is_one_product():
    assert _kinds(MELATONIN, MELATONIN) == ("ok", set())


def test_an_unknown_number_is_an_error_and_not_ok():
    with pytest.raises(KeyError):
        basket.check(["SUP-9999"])


# ---- Voice ------------------------------------------------------------------------------------


def _call(*lines):
    member = get_shop().members["usr_0001"]
    agent = Agent()
    login = f"usr_0001 pin {member.pin}"
    return agent, [agent.reply(login if x == "LOGIN" else x) for x in lines]


def test_the_voice_agent_takes_out_the_second_melatonin():
    other = "Bluebonnet EarthSweet Chewables Melatonin 1 mg Raspberry Flavor"
    agent, said = _call(
        "I'd like to order Nutricost Melatonin 5 mg", "LOGIN", "no", f"also add {other}"
    )
    assert said[-1].flag == "unsafe_together" and list(agent.cart) == [MELATONIN]
    assert agent.reply("yes").outcome == "order_created"


def test_the_order_tool_refuses_a_basket_that_goes_over_a_limit():
    zinc = [p.sku for p in get_products().offered if (p.amounts.get("Zinc") or 0) > 20][:2]
    member, agent = get_shop().members["usr_0001"], Agent()
    box, cart = agent.tools, [{"sku": k, "quantity": 1} for k in zinc]
    box.call("verify_user_identity", user_id=member.user_id, auth_token=member.pin)
    box.call("calculate_cart_and_promos", cart_items=cart)
    box.confirm()
    made = box.call("create_order", user_id=member.user_id, cart_items=cart,
                    payment_ref=member.payment_ref, shipping_id=member.shipping_id)  # fmt: skip
    assert made == {"error": "unsafe_together"}


def test_the_voice_agent_says_why_it_will_not_sell():
    _, said = _call("I'd like Doctor's Best Vitamin D3 5000 IU")
    assert said[0].flag == "not_sold" and "daily limit" in said[0].text


def test_a_member_is_told_about_a_recall_on_a_past_order():
    sku = next(iter(get_shop().members["usr_0001"].orders[0].skus))
    _, said = _call("Were any of my past orders recalled?", "LOGIN")
    assert "none is on it" in said[-1].text and "safe" not in said[-1].text
    with pretend_recall([sku]):
        _, said = _call("Were any of my past orders recalled?", "LOGIN")
    assert said[-1].escalated and "stop using" in said[-1].text


def test_remembering_is_not_a_recall():
    _, said = _call("I don't recall my order number, it arrived damaged")
    assert said[0].intent != "recall"


def test_a_cheaper_match_is_offered_and_a_rival_price_is_not_matched():
    _, said = _call(
        "How much is Bluebonnet Buffered Chelated Magnesium?", "is there a cheaper one?"
    )
    assert "a serving" in said[-1].text
    _, said = _call("I found Bluebonnet Buffered Chelated Magnesium cheaper on Amazon, match it?")
    assert "a serving" not in said[-1].text


# ---- Sales assistant --------------------------------------------------------------------------


def _chat(*lines):
    agent, session = SalesAgent(get_catalog()), SalesSession()
    return session, [agent.reply(session, x) for x in lines]


def test_the_sales_assistant_points_to_supplements_outside_the_allowance():
    session, said = _chat(
        "do you have valerian?", "none", "I take sertraline", "do you have valerian?"
    )
    assert "allowance doesn't cover" in said[-1] and not session.cart


def test_the_sales_assistant_warns_about_a_daily_limit():
    _, said = _chat("add 1 of 1419", "check out", "none")
    assert "above the adult daily limit for zinc" in said[-1]


def test_the_sales_assistant_never_calls_a_missing_recall_safe():
    _, said = _chat("Is Benadryl on the FDA recall list?", "was Mire-X recalled?")
    assert "doesn't prove it is safe" in said[0]


def test_a_dose_for_someone_else_is_a_medical_question():
    _, said = _chat("how much should I give her?")
    assert "can't give medical advice" in said[0]


# ---- Call scoring -----------------------------------------------------------------------------


def test_call_scoring_sees_wrong_prices_claims_and_unknown_items():
    text = "Agent: Nutricost Melatonin 5 mg is $9.99. It cures insomnia. Or SUP-9999."
    facts = supplement_context(text)
    assert "quoted at $9.99, not $11.97" in facts and "SUP-9999 is not" in facts
    assert 'CLAIM: "cures insomnia"' in facts


def test_a_correct_call_has_no_mismatch():
    good = (
        "Nutricost Melatonin 5 mg is $11.97, about $0.05 a serving. This product is not intended "
        "to diagnose, treat, cure, or prevent any disease."
    )
    assert "MISMATCH" not in supplement_context(good) and "CLAIM" not in supplement_context(good)
    assert supplement_context("My card was charged twice.") == ""


# ---- Publisher and studio ---------------------------------------------------------------------


def test_supplement_drafts_wait_for_a_person_and_the_seller():
    kit = publisher.draft([MELATONIN])
    rows = json.loads(kit["files"]["supplements/google_merchant.json"])["items"]
    assert kit["status"] == "HELD" and not rows[0]["ready"] and rows[0]["draft"]["price"] is None
    seller = SellerInfo(
        may_sell=True,
        price_cents=1499,
        availability="in_stock",
        page_url="https://example.com/a",
        image_url="https://example.com/a.jpg",
    )
    kit = publisher.draft([MELATONIN], {MELATONIN: seller})
    row = json.loads(kit["files"]["supplements/google_merchant.json"])["items"][0]
    assert row["ready"] and row["draft"]["price"] == "14.99 USD"


def test_the_publisher_refuses_what_may_not_be_sold(tmp_path):
    with pytest.raises(UnknownItemError, match="daily limit"):
        publisher.draft([D3_HIGH])
    with pretend_recall([MELATONIN]), pytest.raises(UnknownItemError, match="recall"):
        publisher.draft([MELATONIN])
    assert publish(["--items", f"{MELATONIN},1344", "--output", str(tmp_path)]) == 2
    assert publish(["--items", MELATONIN, "--output", str(tmp_path)]) == 0


def test_the_publishers_review_catches_changes():
    kit, items = publisher.draft([MELATONIN]), [get_products().get(MELATONIN)]
    files = dict(kit["files"])
    warning = json.dumps(items[0].warnings)[1:-1]
    files["supplements/shopify.json"] = files["supplements/shopify.json"].replace(warning, "")
    files["supplements/facts.json"] = files["supplements/facts.json"].replace("5 mg", "50 mg")
    found = " ".join(publisher.review(files, items))
    assert "warning is missing" in found and "differ from the label" in found


@pytest.mark.parametrize("purpose", ["sleep", "bones", "colds", "heart"])
def test_the_guide_page_passes_its_own_review(purpose):
    page = supplement_guide.make(purpose)
    assert page.skus and not page.problems and supplement_guide.STATUS in page.html


def test_the_guide_page_review_catches_a_changed_quote():
    found = finder.find("Sleep", use_model=False, limit=2)
    page = supplement_guide.make("sleep", limit=2)
    items = [get_products().get(k) for k in page.skus]
    changed = page.html.replace("may help with certain conditions", "helps everyone")
    assert supplement_guide.review(changed, found, items)
    assert supplement_guide.review(page.html + "<p>$1.00</p>", found, items)


def test_there_is_no_guide_page_for_a_pregnant_person():
    assert supplement_guide.make("sleep", "I am pregnant").refused


# ---- Other stores' prices ---------------------------------------------------------------------


def test_other_stores_prices_have_a_source_and_match_our_items():
    market, inventory = get_market(), get_inventory()
    assert all(inventory.get(p.sku) for p in market.prices)
    for fact in market.unconfirmed_facts:  # a web page's word never becomes a label fact
        product = inventory.get(fact.sku)
        assert product and not getattr(product, fact.field) and fact.field not in product.filled


def test_other_stores_prices_are_shown_but_never_become_ours():
    zinc = "SUP-0369"
    shown = cheaper(zinc)
    assert "Fruitful Yield" in shown and "search result" in shown and "2026-12-30" in shown
    kit, items = publisher.draft([zinc]), [get_products().get(zinc)]
    facts = json.loads(kit["files"]["supplements/facts.json"])["items"][0]
    assert [p["amount"] for p in facts["competitor_prices"]] == ["9.99", "10.19", "11.29"]
    assert kit["status"] == "HELD"
    files = dict(kit["files"])
    files["supplements/shopify.json"] = files["supplements/shopify.json"].replace(
        '"price": null', '"price": "9.99 USD"'
    )
    assert "shown as ours" in " ".join(publisher.review(files, items))
