"""Hands an approved campaign to OpenAI: as files for Ads Manager, or through the Ads API.

OpenAI lets supplement ads run in the US only, for advertisers it has approved. Its key is made in
Ads Manager and is not the key for language models. Everything is created paused.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
from typing import Any

from shared.net import Http

BASE = "https://api.ads.openai.com/v1/"


def bulk_job(p: dict[str, Any]) -> dict[str, Any]:
    """One request body for OpenAI's bulk API, set to check only. Goals it can't express, such as
    conversions, still need the bid and event set in Ads Manager."""
    c, g, sku = p["campaign"], p["ad_group"], p["sku"].lower()
    bid = g["bidding_config"]
    group = {"campaign_idempotency_key": f"campaign-{sku}", "name": g["name"],
             "context_hints": g["context_hints"], "status": "paused"}  # fmt: skip
    if "max_bid_micros" in bid:
        views = bid["billing_event_type"] == "impression"
        group["max_cpm_bid_micros" if views else "max_bid_micros"] = bid["max_bid_micros"]
    operations = [
        {"operation_id": "campaign", "type": "campaign.create",
         "idempotency_key": f"campaign-{sku}",
         "input": {"name": c["name"], "status": "paused", "budget_type": "daily",
                   "max_budget_micros": c["budget"]["daily_spend_limit_micros"],
                   "billing_event_type": bid["billing_event_type"], "target_countries": ["US"]}},
        {"operation_id": "ad-group", "type": "ad_group.create",
         "idempotency_key": f"group-{sku}", "input": group},
    ]  # fmt: skip
    for n, ad in enumerate(p["ads"], 1):
        made = ad["creative"]
        operations.append(
            {"operation_id": f"ad-{n}", "type": "ad.create", "idempotency_key": f"ad-{sku}-{n}",
             "input": {"campaign_idempotency_key": f"campaign-{sku}",
                       "ad_group_idempotency_key": f"group-{sku}", "title": made["title"],
                       "body": made["body"], "target_url": made["target_url"],
                       "source_image_url": p["image_url"], "status": "paused"}}
        )  # fmt: skip
    return {"validate_only": True, "partial_failure": False, "operations": operations}


def _csv(rows: list[dict[str, Any]]) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def files(p: dict[str, Any]) -> dict[str, str]:
    """One sheet each for campaigns, ad groups and ads, as in OpenAI's upload template. OpenAI
    doesn't document the column names, so match them to the template your account downloads."""
    c, g = p["campaign"], p["ad_group"]
    bid = g["bidding_config"]
    return {
        "campaigns.csv": _csv([{
            "campaign_name": c["name"], "objective": c["bidding_type"], "status": "paused",
            "daily_budget_usd": c["budget"]["daily_spend_limit_micros"] / 1e6, "countries": "US",
        }]),
        "ad_groups.csv": _csv([{
            "campaign_name": c["name"], "ad_group_name": g["name"], "status": "paused",
            "context_hints": " | ".join(g["context_hints"]),
            "max_bid_usd": bid.get("max_bid_micros", 0) / 1e6 or "",
        }]),
        "ads.csv": _csv([{
            "campaign_name": c["name"], "ad_group_name": g["name"], "ad_name": a["name"],
            "title": a["creative"]["title"], "description": a["creative"]["body"],
            "landing_page_url": a["creative"]["target_url"], "image_url": p["image_url"],
            "status": "paused",
        } for a in p["ads"]]),
        "bulk_api_job.json": json.dumps(bulk_job(p), indent=2, ensure_ascii=False) + "\n",
    }  # fmt: skip


class OpenAIAds:
    def __init__(self, http: Http, key: str) -> None:
        self._http, self._headers = http, {"Authorization": f"Bearer {key}"}

    async def _post(self, path: str, body: dict[str, Any], once: str) -> dict[str, Any]:
        """``once`` makes a retry return the first result instead of a second campaign."""
        key = hashlib.sha256(f"{once}:{json.dumps(body, sort_keys=True)}".encode()).hexdigest()
        return await self._http.post(BASE + path, body, {**self._headers, "Idempotency-Key": key})

    async def push(self, p: dict[str, Any], once: str) -> dict[str, Any]:
        campaign = await self._post("campaigns", p["campaign"], f"{once}:campaign")
        group = await self._post(
            "ad_groups", {**p["ad_group"], "campaign_id": campaign["id"]}, f"{once}:group"
        )
        image = await self._post("upload", {"image_url": p["image_url"]}, f"{once}:image")
        made = []
        for n, ad in enumerate(p["ads"]):
            creative = {**ad["creative"], "file_id": image["file_id"]}
            body = {**ad, "ad_group_id": group["id"], "creative": creative}
            made.append((await self._post("ads", body, f"{once}:ad{n}"))["id"])
        return {"campaign": campaign["id"], "ad_group": group["id"], "ads": made}
