"""Read-only MCP server for the catalog, so agents on any cloud share one source of prices.

    pip install -e ".[mcp]"
    python -m src.catalog.mcp_server          # http://127.0.0.1:8080/mcp
    python -m src.catalog.mcp_server --stdio  # for desktop clients

It has no login of its own. Put it behind your cloud's authentication before exposing it.
"""

from __future__ import annotations

import os
import sys
from typing import Any

from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel

from src.catalog.models import Product
from src.catalog.store import SearchFilters, get_catalog
from src.safety import faa, insurance
from src.safety.registry import Contents, Registry, get_registry
from src.safety.schemas import PilotFitnessResult, PlanName

mcp = FastMCP(
    "HealthSpringOTCCatalog",
    host=os.environ.get("MCP_HOST", "127.0.0.1"),
    port=int(os.environ.get("PORT", "8080")),
)


def _registry() -> Registry:
    return get_registry(get_catalog())


def _record(p: Product) -> dict[str, Any]:
    return {
        "item_number": p.item_number,
        "category": p.category,
        "name": p.name,
        "strength": p.strength,
        "packaging": p.packaging,
        "price_usd": p.price_cents / 100,
        "part_b_d_flag": p.part_b_d,
        "dual_purpose_flag": p.dual_purpose,
        "catalog_page": p.page,
    }


@mcp.tool()
def search_otc_catalog(category_or_symptom: str, max_price: float = 500.0) -> dict[str, Any]:
    """Search the HealthSpring 2026 OTC catalog by section or everyday words ("stuffy nose")."""
    filters = SearchFilters(max_price_cents=round(max_price * 100))
    found = get_catalog().search(category_or_symptom, filters, limit=25)
    return {"matches": [_record(p) for p in found], "count": len(found)}


@mcp.tool()
def lookup_active_ingredient(ingredient_name: str) -> dict[str, Any]:
    """FDA list entries, UNII codes and catalog items for an ingredient or brand name.

    An ingredient that is missing from the FDA list (a 2010 document that leaves out newer
    medicines such as loratadine) returns found_in_fda_list=false, not an invented code.
    """
    registry = _registry()
    rows = registry.lookup_fda(ingredient_name)
    names = registry.find(ingredient_name)
    items = {
        n: [
            {
                "item_number": p.item_number,
                "name": p.name,
                "basis": registry.contents(p.item_number).basis,
            }
            for p in registry.items_with(n)
        ]
        for n in names
    }
    return {
        "recognized_ingredients": names,
        "found_in_fda_list": bool(rows),
        "fda_entries": [
            {
                "name": r["name"],
                "unii": r["unii"],
                "damaged_codes_ignored": len(r["bad_unii"]),
                "uses": r["uses"],
            }
            for r in rows
        ],
        "catalog_items": items,
    }


@mcp.tool()
def check_faa_pilot_status(active_ingredient: str, is_first_time: bool = False) -> dict[str, Any]:
    """Fitness to fly for an ingredient or brand, from the FAA OTC guide (08/28/2024).

    wait_time_hours is 0 when the guide gives no figure. If clearance_required is true, the
    pilot also needs an aviation medical examiner's agreement.
    """
    registry = _registry()
    names = registry.find(active_ingredient)
    if not names:
        return PilotFitnessResult(
            is_pilot=True,
            faa_status="CONDITIONAL_GROUND_TRIAL",
            wait_time_hours=faa.GROUND_TRIAL_HOURS,
            rationale=f"{active_ingredient} was not recognized. Don't fly until your AME agrees.",
            clearance_required=True,
        ).model_dump()
    ingredients = tuple(registry.ingredients[n] for n in names)
    contents = Contents(basis="printed", ingredients=ingredients)
    return faa.check_contents(contents, () if is_first_time else names).model_dump()


@mcp.tool()
def verify_insurance_limits(
    item_number: str, quantity: int, plan_id: PlanName = "HealthSpring_2026_Flex"
) -> dict[str, Any]:
    """Check one item against the HealthSpring benefit rules or Aetna's list and quantity limits."""
    try:
        return insurance.verify({item_number: quantity}, plan_id, get_catalog()).model_dump()
    except (KeyError, ValueError) as e:
        return {"error": str(e.args[0])}


class CartItem(BaseModel):
    item_number: str
    quantity: int = 1


@mcp.tool()
def calculate_cart_total(
    items: list[CartItem], flex_balance_usd: float | None = None
) -> dict[str, Any]:
    """Exact total for a list of {item_number, quantity}, compared with the balance if given."""
    cart: dict[str, int] = {}
    for item in items:
        cart[item.item_number] = cart.get(item.item_number, 0) + item.quantity
    allowance = None if flex_balance_usd is None else round(flex_balance_usd * 100)
    try:
        total = get_catalog().total(cart, allowance)
    except (KeyError, ValueError) as e:
        return {"error": str(e.args[0])}
    left = total.remaining_cents
    return {
        "lines": [
            {**_record(ln.product), "quantity": ln.quantity, "line_total_usd": ln.total_cents / 100}
            for ln in total.lines
        ],
        "subtotal_usd": total.subtotal_cents / 100,
        "remaining_allowance_usd": None if left is None else max(0, left) / 100,
        "out_of_pocket_usd": None if left is None else max(0, -left) / 100,
        "note": "Before sales tax.",
    }


def main() -> None:
    mcp.run(transport="stdio" if "--stdio" in sys.argv else "streamable-http")


if __name__ == "__main__":
    main()
