"""Hands an approved campaign to Google: a file for Google Ads Editor, or the Google Ads API.

The API path makes the Search campaign, paused, in one request that either works as a whole or
changes nothing. Performance Max is exported as text, because it needs pictures and a Merchant
Center link that a person sets up. ``pip install google-ads`` for the API.
"""

from __future__ import annotations

import csv
import io
import json
import re
from typing import Any

US, ENGLISH = "geoTargetConstants/2840", "languageConstants/1000"


def customer(number: str) -> str:
    digits = number.replace("-", "").strip()
    if not re.fullmatch(r"\d{10}", digits):
        raise ValueError("The customer ID must have ten digits, such as 123-456-7890.")
    return digits


def editor_csv(p: dict[str, Any]) -> str:
    """One row per object, with the column names Google Ads Editor recognizes on import."""
    c, group = p["campaign"], p["ad_group"]
    rows: list[dict[str, Any]] = [
        {"Campaign": c["name"], "Campaign Type": "Search", "Campaign Status": "Paused",
         "Budget": f"{c['daily_budget_micros'] / 1e6:.2f}", "Budget type": "Daily",
         "Networks": "Google search", "Languages": "en", "Location": "United States",
         "Bid Strategy Type": "Manual CPC"},
        {"Campaign": c["name"], "Ad Group": group, "Ad Group Status": "Paused",
         "Max CPC": f"{c['max_cpc_micros'] / 1e6:.2f}"},
    ]  # fmt: skip
    rows += [{"Campaign": c["name"], "Ad Group": group, "Keyword": k, "Criterion Type": "Phrase",
              "Status": "Enabled"} for k in p["keywords"]]  # fmt: skip
    rows += [{"Campaign": c["name"], "Keyword": k, "Criterion Type": "Campaign Negative Phrase"}
             for k in p["negative_keywords"]]  # fmt: skip
    ad: dict[str, Any] = {
        "Campaign": c["name"],
        "Ad Group": group,
        "Status": "Paused",
        "Ad type": "Responsive search ad",
        "Final URL": p["ad"]["final_url"],
    }
    ad |= {f"Headline {n}": h for n, h in enumerate(p["ad"]["headlines"], 1)}
    ad |= {f"Description {n}": d for n, d in enumerate(p["ad"]["descriptions"], 1)}
    rows.append(ad)
    rows += [{"Campaign": c["name"], "Callout text": t} for t in p["callouts"]]
    rows += [{"Campaign": c["name"], "Link Text": s["text"], "Final URL": s["url"]}
             for s in p["sitelinks"]]  # fmt: skip
    out = io.StringIO()
    writer = csv.DictWriter(out, list(dict.fromkeys(k for r in rows for k in r)),
                            lineterminator="\n")  # fmt: skip
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def files(p: dict[str, Any]) -> dict[str, str]:
    pmax = json.dumps(p["performance_max"], indent=2, ensure_ascii=False) + "\n"
    return {"google_ads_editor.csv": editor_csv(p), "performance_max.json": pmax}


def operations(client: Any, customer_id: str, p: dict[str, Any]) -> list[Any]:
    """Everything for one paused Search campaign. Negative numbers link the new objects."""
    enums, base = client.enums, f"customers/{customer_id}"
    budget_name, campaign_name, group_name = (
        f"{base}/campaignBudgets/-1", f"{base}/campaigns/-2", f"{base}/adGroups/-3"
    )  # fmt: skip
    out: list[Any] = []

    def new(kind: str) -> Any:
        operation = client.get_type("MutateOperation")
        out.append(operation)
        return getattr(operation, f"{kind}_operation").create

    c = p["campaign"]
    budget = new("campaign_budget")
    budget.resource_name, budget.name = budget_name, f"{c['name']} budget"
    budget.amount_micros, budget.explicitly_shared = c["daily_budget_micros"], False

    campaign = new("campaign")
    campaign.resource_name, campaign.name = campaign_name, c["name"]
    campaign.campaign_budget = budget_name
    campaign.status = enums.CampaignStatusEnum.PAUSED
    campaign.advertising_channel_type = enums.AdvertisingChannelTypeEnum.SEARCH
    campaign.manual_cpc.enhanced_cpc_enabled = False
    campaign.network_settings.target_google_search = True
    campaign.network_settings.target_search_network = False
    campaign.network_settings.target_content_network = False
    campaign.contains_eu_political_advertising = (
        enums.EuPoliticalAdvertisingStatusEnum.DOES_NOT_CONTAIN_EU_POLITICAL_ADVERTISING
    )
    place = new("campaign_criterion")
    place.campaign, place.location.geo_target_constant = campaign_name, US
    language = new("campaign_criterion")
    language.campaign, language.language.language_constant = campaign_name, ENGLISH
    for word in p["negative_keywords"]:
        row = new("campaign_criterion")
        row.campaign, row.negative, row.keyword.text = campaign_name, True, word
        row.keyword.match_type = enums.KeywordMatchTypeEnum.PHRASE

    group = new("ad_group")
    group.resource_name, group.name, group.campaign = group_name, p["ad_group"], campaign_name
    group.status = enums.AdGroupStatusEnum.PAUSED
    group.type_ = enums.AdGroupTypeEnum.SEARCH_STANDARD
    group.cpc_bid_micros = c["max_cpc_micros"]
    for word in p["keywords"]:
        row = new("ad_group_criterion")
        row.ad_group, row.keyword.text = group_name, word
        row.keyword.match_type = enums.KeywordMatchTypeEnum.PHRASE
        row.status = enums.AdGroupCriterionStatusEnum.ENABLED

    ad = new("ad_group_ad")
    ad.ad_group, ad.status = group_name, enums.AdGroupAdStatusEnum.PAUSED
    ad.ad.final_urls.append(p["ad"]["final_url"])
    for field in ("headlines", "descriptions"):
        for text in p["ad"][field]:
            asset = client.get_type("AdTextAsset")
            asset.text = text
            getattr(ad.ad.responsive_search_ad, field).append(asset)

    links = [("CALLOUT", t, None) for t in p["callouts"]]
    links += [("SITELINK", s["text"], s["url"]) for s in p["sitelinks"]]
    for n, (kind, text, url) in enumerate(links, 10):
        asset = new("asset")
        asset.resource_name = f"{base}/assets/-{n}"
        if url:
            asset.sitelink_asset.link_text = text
            asset.final_urls.append(url)
        else:
            asset.callout_asset.callout_text = text
        link = new("campaign_asset")
        link.campaign, link.asset = campaign_name, f"{base}/assets/-{n}"
        link.field_type = getattr(enums.AssetFieldTypeEnum, kind)
    return out


def push(p: dict[str, Any], customer_id: str, settings: dict[str, Any]) -> dict[str, Any]:
    from google.ads.googleads.client import GoogleAdsClient

    client = GoogleAdsClient.load_from_dict({**settings, "use_proto_plus": True})
    service = client.get_service("GoogleAdsService")
    reply = service.mutate(
        customer_id=customer_id, mutate_operations=operations(client, customer_id, p)
    )
    names = [r.campaign_result.resource_name for r in reply.mutate_operation_responses]
    return {"campaign": next(n for n in names if n)}
