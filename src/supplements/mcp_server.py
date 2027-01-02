"""MCP server: a data store for supplements on the US market. It only reads.

    python -m src.supplements.mcp_server --stdio    # for desktop clients
    python -m src.supplements.mcp_server            # http://127.0.0.1:8000/mcp

Label facts come from NIH. Amazon's ASIN, rank and photo come from Amazon's own Selling Partner API
when you give it a login (SP_API_* settings). Its web pages are never scraped.
"""

from __future__ import annotations

import sys
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP
from pydantic import ValidationError

from src import basket
from src.products import get_products
from src.publisher import amazon
from src.supplements import finder, nutrition_rag, plans, sources
from src.supplements.graph import get_graph
from src.supplements.graph_rag import ask
from src.supplements.label_store import LabelStore, StoreMissingError
from src.supplements.market import get_market
from src.supplements.models import get_guide, get_inventory
from src.supplements.updates import get_updates

mcp = FastMCP("SupplementDataStore")


@mcp.tool()
def store_status() -> dict[str, Any]:
    """How many labels the store holds, how new they are, and what is not set up."""
    inventory = get_inventory()
    found: dict[str, Any] = {
        "inventory_items": len(inventory.products),
        "inventory_built": inventory.built,
        "ingredients_in_nih_guide": len(get_guide().ingredients),
        "graph": get_graph().size(),
    }
    try:
        found["label_store"] = LabelStore().about()
    except StoreMissingError as e:
        found["label_store"] = {"error": str(e)}
    return found


@mcp.tool()
def search_supplements(
    query: str = "",
    ingredient: str = "",
    brand: str = "",
    limit: int = 10,
    include_fda_concerns: bool = False,
) -> dict[str, Any]:
    """Search about 122,000 US supplement labels by words, ingredient or brand.

    Labels naming an ingredient the FDA objects to are left out unless you ask for them.
    """
    try:
        rows = LabelStore().search(query, ingredient, brand, limit, include_fda_concerns)
    except StoreMissingError as e:
        return {"error": str(e)}
    return {"count": len(rows), "labels": rows}


@mcp.tool()
def get_supplement(label_id: str = "", barcode: str = "") -> dict[str, Any]:
    """Every fact held for one label: ingredients, amounts, directions, warnings and claims.

    If this shop's inventory has the barcode, its price, stock and photo link are added.
    """
    try:
        rows = LabelStore().get(label_id, barcode)
    except StoreMissingError as e:
        return {"error": str(e)}
    if not rows:
        return {"error": "No label on the US market has this number."}
    codes = {r["barcode"] for r in rows if r["barcode"]}
    offers = [
        {"sku": p.sku, "price": p.price, "price_date": p.price_date, "in_stock": p.in_stock,
         "image_url": p.image_url, "product_url": p.product_url, "asin": p.asin,
         "description": p.description, "rating": p.rating, "reviews": p.reviews,
         "california_warning": p.store_warning, "filled_from": p.filled,
         "printed_by_neither_source": p.not_stated,
         "seen_at_other_stores": [
             s.model_dump(exclude={"sku"}) | {"read_on": get_market().read_on}
             for s in get_market().seen(p.sku)],
         "unconfirmed_facts": [
             f.model_dump(exclude={"sku"}) for f in get_market().unconfirmed(p.sku)]}
        for p in get_inventory().products if p.barcode in codes
    ]  # fmt: skip
    return {"labels": rows, "offers": offers}


@mcp.tool()
def get_ingredient_guide(name: str) -> dict[str, Any]:
    """What NIH says an ingredient is used for, how good the evidence is, and its risks."""
    guide = get_guide()
    keys = finder.named_ingredients(name.lower(), guide)
    if not keys:
        return {"error": "The NIH guide has no entry for this name. That is not a safety result."}
    return {
        "entries": [
            {
                "name": guide.ingredients[k].name,
                "uses": [
                    {"purpose": guide.purposes[u.purpose].name, "evidence": u.evidence,
                     "meaning": finder.GRADES[u.evidence], "quote": u.quote}
                    for u in guide.ingredients[k].uses
                ],
                "risks": guide.ingredients[k].risks,
                "ask_first_if": [guide.people[c].name for c in guide.ingredients[k].caution],
                "source": guide.ingredients[k].url,
            }
            for k in keys
        ],
        "notice": finder.NOTICE,
    }  # fmt: skip


@mcp.tool()
def match_supplements_to_need(need: str, about_person: str = "") -> dict[str, Any]:
    """Products for a need such as "sleep", checked against medicines, conditions and allergies.

    Put those in about_person. The answer may refer the person to a pharmacist instead.
    """
    return finder.find(need, about_person, use_model=False).model_dump()


@mcp.tool()
def ask_supplement_graph(question: str, about_person: str = "") -> dict[str, Any]:
    """Answer from the graph of ingredients, needs, medicines, side effects and studies.

    For questions that need more than one step, such as "what interacts with blood thinners",
    "help for sleep that won't upset my stomach" or "is turmeric effective for joints". The reply
    holds the links walked (nodes, edges), quoted studies, and what was held back and why.
    """
    return ask(question, about_person).model_dump()


@mcp.tool()
def search_official_pages(question: str) -> dict[str, Any]:
    """Quotes from NIH fact sheets and Nutrition.gov, with links, and the sites we only link to."""
    return {
        **sources.search(question),
        "other_sites": [
            {"name": s.name, "url": s.home, "offers": s.offers}
            for s in sources.registry().values()
            if s.use == "link"
        ],
        "notice": finder.NOTICE,
    }


@mcp.tool()
def ask_nutrition_textbook(question: str, about_person: str = "") -> dict[str, Any]:
    """Answer from an open nutrition textbook: what a nutrient does, which foods hold it, how much
    a day, who runs short, what helps or blocks its uptake. Every quote comes with its page.

    Put the diet and allergies in about_person to fit the foods to them.
    """
    return nutrition_rag.ask(question, about_person).model_dump()


@mcp.tool()
def make_nutrition_plan(
    age: int,
    sex: Literal["man", "woman"],
    diet: Literal["everything", "vegetarian", "vegan"] = "everything",
    goals: list[Literal["bones", "immune", "digestion", "training"]] | None = None,
    about_person: str = "",
    monthly_budget: float | None = None,
) -> dict[str, Any]:
    """A food-first plan for one adult of 19 or older: daily amounts, two sample days, and a
    supplement only where the food leaves a gap. Refers pregnancy and kidney or liver disease to
    a clinician. Put medicines, conditions and allergies in about_person.
    """
    try:
        request = plans.PlanRequest(
            age=age, sex=sex, diet=diet, goals=goals or [], about_me=about_person,
            monthly_budget=monthly_budget,
        )  # fmt: skip
    except ValidationError as e:
        return {"error": "; ".join(f"{x['loc'][0]}: {x['msg']}" for x in e.errors())}
    return plans.make(request).model_dump()


@mcp.tool()
def check_together(skus: list[str], about_person: str = "") -> dict[str, Any]:
    """Check up to 20 products as one basket: daily limits added up, the same herb twice, and
    warnings next to medicines. Takes SUP- numbers and HealthSpring catalog item numbers.

    "ok" means only that these rules found nothing. It is not a safety promise.
    """
    if not 1 <= len(skus) <= 20:
        return {"error": "Give 1 to 20 product numbers."}
    try:
        return basket.check(skus, about_person).model_dump()
    except KeyError as e:
        return {"error": f"Not in our lists: {e.args[0]}"}


@mcp.tool()
def find_cheaper_match(sku: str) -> dict[str, Any]:
    """Products with the same single ingredient in about the same amount (within a quarter) that
    cost less per serving."""
    products = get_products()
    if (this := products.get(sku)) is None:
        return {"error": "Not in our lists."}
    keys = {"sku", "name", "size", "contains", "price_cents"}
    rows = [this, *products.cheaper(sku)]
    shown = [{**p.model_dump(include=keys), "price_per_serving": p.per_serving} for p in rows]
    return {"product": shown[0], "cheaper": shown[1:]}


@mcp.tool()
def get_fda_updates(query: str = "", limit: int = 20) -> dict[str, Any]:
    """The newest FDA supplement recalls, hidden-drug warnings and news, as of ``read_on``.

    Give a product, brand or ingredient to search. No match does not mean a product is safe.
    """
    updates = get_updates()
    if updates is None:
        return {"error": "Not collected yet. Run python -m src.supplements.updates."}
    words, limit = query.lower().split(), max(1, min(limit, 100))
    found: dict[str, Any] = {"read_on": updates.read_on}
    for kind in ("recalls", "warnings", "news"):
        rows = [r.model_dump() for r in getattr(updates, kind)]
        rows = [r for r in rows if all(w in str(r).lower() for w in words)]
        found[kind] = {"count": len(rows), "newest": rows[:limit]}
    return found


@mcp.tool()
def get_amazon_listing(barcode: str) -> dict[str, Any]:
    """Amazon's ASIN, title, brand, sales rank and photo link for one barcode.

    Without an Amazon seller login this returns status UNAVAILABLE, never a guess.
    """
    try:
        return {"status": "AVAILABLE", "listings": amazon.SellingPartnerApi().by_barcode(barcode)}
    except amazon.AmazonError as e:
        return {"status": "UNAVAILABLE", "reason": str(e)}


if __name__ == "__main__":
    mcp.run(transport="stdio" if "--stdio" in sys.argv else "streamable-http")
