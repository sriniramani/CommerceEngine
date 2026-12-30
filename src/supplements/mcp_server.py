"""MCP server: a data store for supplements on the US market. It only reads.

    python -m src.supplements.mcp_server --stdio    # for desktop clients
    python -m src.supplements.mcp_server            # http://127.0.0.1:8000/mcp

Label facts come from NIH. Amazon's ASIN, rank and photo come from Amazon's own Selling Partner API
when you give it a login (SP_API_* settings). Its web pages are never scraped.
"""

from __future__ import annotations

import sys
from typing import Any

from mcp.server.fastmcp import FastMCP

from src.publisher import amazon
from src.supplements import finder
from src.supplements.label_store import LabelStore, StoreMissingError
from src.supplements.models import get_guide, get_inventory

mcp = FastMCP("SupplementDataStore")


@mcp.tool()
def store_status() -> dict[str, Any]:
    """How many labels the store holds, how new they are, and what is not set up."""
    inventory = get_inventory()
    found: dict[str, Any] = {
        "inventory_items": len(inventory.products),
        "inventory_built": inventory.built,
        "ingredients_in_nih_guide": len(get_guide().ingredients),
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
         "image_url": p.image_url, "product_url": p.product_url, "asin": p.asin}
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
