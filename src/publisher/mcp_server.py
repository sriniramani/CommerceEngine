"""MCP server for the commerce publisher. It can read and draft. It has no tool that publishes.

python -m src.publisher.mcp_server --stdio
"""

from __future__ import annotations

import sys
from typing import Any

from mcp.server.fastmcp import FastMCP

from src.catalog.store import get_catalog
from src.publisher import amazon, pipeline, supplements
from src.publisher.items import UnknownItemError
from src.safety.registry import get_registry

mcp = FastMCP("CommercePublisher")


@mcp.tool()
def get_competitive_intel(asin: str) -> dict[str, Any]:
    """Amazon's Buy Box price, lowest FBA price and sales rank for one ASIN.

    Without an Amazon login this returns status UNAVAILABLE, never an estimate.
    """
    try:
        return {
            "status": "AVAILABLE",
            **amazon.SellingPartnerApi().intel(asin).model_dump(mode="json"),
        }
    except amazon.AmazonError as e:
        return {"status": "UNAVAILABLE", "reason": str(e)}


@mcp.tool()
def draft_product(item_numbers: list[str]) -> dict[str, Any]:
    """Draft items for every channel. A person must review the drafts before any use.

    Give catalog item numbers, or SUP- numbers from the supplement inventory, but not both.
    """
    try:
        if item_numbers and all(map(supplements.is_supplement, item_numbers)):
            return supplements.draft(item_numbers)
        kit = pipeline.run(item_numbers, get_registry(get_catalog()))
    except UnknownItemError as e:
        return {"error": str(e)}
    drafts = {k: v for k, v in kit.files.items() if k.startswith("channels/")}
    return {
        "status": kit.status,
        "problems": kit.problems,
        "channels": kit.readiness,
        "drafts": drafts if not kit.problems else {},
    }


if __name__ == "__main__":
    mcp.run(transport="stdio" if "--stdio" in sys.argv else "streamable-http")
