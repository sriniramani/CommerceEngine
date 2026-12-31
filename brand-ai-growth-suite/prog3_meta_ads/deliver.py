"""Meta's Marketing API: campaign, ad set, creative, ad, in that order and always paused.

It needs a System User token from Business Manager with ads_management and ads_read, and a Page.
"""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

from shared.net import CallError, Http

VERSION = "v27.0"  # newest on 2026-12-31
BASE = f"https://graph.facebook.com/{VERSION}/"
# Meta stopped returning the 7 and 28 day view windows in January 2026.
WINDOWS = ["28d_click", "1d_view"]


def account(number: str) -> str:
    digits = number.strip().removeprefix("act_")
    if not re.fullmatch(r"\d{5,20}", digits):
        raise ValueError("The ad account must look like act_1234567890.")
    return f"act_{digits}"


class PartlyCreatedError(CallError):
    """Some paused objects exist at Meta. ``made`` lists them, so nothing is created twice."""

    def __init__(self, message: str, made: dict[str, Any]) -> None:
        super().__init__(message)
        self.made = made


class MetaAds:
    def __init__(self, http: Http, token: str) -> None:
        self._http, self._headers = http, {"Authorization": f"Bearer {token}"}

    async def _create(self, path: str, body: dict[str, Any]) -> str:
        # Meta has no key that makes a retry safe, so a create is sent once only.
        reply = await self._http.post(BASE + path, body, self._headers, tries=1)
        return str(reply["id"])

    async def push(self, p: dict[str, Any], ad_account: str, page_id: str) -> dict[str, Any]:
        act, made = account(ad_account), {}
        made_ads: list[str] = []
        try:
            made["campaign"] = await self._create(f"{act}/campaigns", p["campaign"])
            made["ad_set"] = await self._create(
                f"{act}/adsets", {**p["ad_set"], "campaign_id": made["campaign"]}
            )
            for ad in p["ads"]:
                creative = await self._create(f"{act}/adcreatives", _creative(ad, page_id))
                made_ads.append(
                    await self._create(f"{act}/ads", {
                        "name": ad["name"], "adset_id": made["ad_set"], "status": "PAUSED",
                        "creative": {"creative_id": creative},
                    })
                )  # fmt: skip
        except CallError as e:
            if made:
                raise PartlyCreatedError(str(e), {**made, "ads": made_ads}) from e
            raise
        return {**made, "ads": made_ads}

    async def insights(self, ad_account: str, since: date, until: date) -> list[dict[str, Any]]:
        """Results by campaign for exact dates, with sales counted up to 28 days after a click."""
        query = {
            "level": "campaign",
            "fields": "campaign_name,impressions,clicks,spend,ctr,cpc,actions",
            "time_range": json.dumps({"since": since.isoformat(), "until": until.isoformat()}),
            "action_attribution_windows": json.dumps(WINDOWS),
            "limit": "100",
        }
        path = f"{account(ad_account)}/insights"
        rows: list[dict[str, Any]] = []
        while True:
            reply = await self._http.get(BASE + path, query, self._headers)
            rows += reply.get("data", [])
            paging = reply.get("paging", {})
            if not paging.get("next"):
                return rows
            query["after"] = paging["cursors"]["after"]

    async def library(self, words: str, countries: list[str]) -> list[dict[str, Any]]:
        """Meta's Ad Library API. It covers ordinary ads only where they ran in the EU or UK."""
        reply = await self._http.get(
            BASE + "ads_archive",
            {
                "search_terms": words, "ad_type": "ALL", "ad_active_status": "ACTIVE",
                "ad_reached_countries": json.dumps(countries), "limit": "10",
                "fields": "page_name,ad_creative_bodies,ad_creative_link_titles,ad_snapshot_url",
            },
            self._headers,
        )  # fmt: skip
        return list(reply.get("data", []))


def _creative(ad: dict[str, Any], page_id: str) -> dict[str, Any]:
    link = {
        "link": ad["link"], "message": ad["message"], "name": ad["headline"],
        "description": ad["description"], "picture": ad["picture"],
        "call_to_action": {"type": ad["call_to_action"], "value": {"link": ad["link"]}},
    }  # fmt: skip
    return {"name": ad["name"], "object_story_spec": {"page_id": page_id, "link_data": link}}


def files(p: dict[str, Any]) -> dict[str, str]:
    return {"meta_campaign.json": json.dumps(p, indent=2, ensure_ascii=False) + "\n"}
