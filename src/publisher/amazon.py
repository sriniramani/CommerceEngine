"""Amazon: read what a product competes with, draft listings, and send only approved ones.

Reads and writes go to Amazon's Selling Partner API. Without a login or a market file, market
facts stay empty: this never makes up a price, rank or review score.

A write needs all of these: a passed review, nothing missing, a named person, and the approval
code of the exact drafts that person read. Any change to a draft changes the code.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import UTC, datetime
from typing import Any, Protocol

from src.publisher.content import Copy
from src.publisher.items import Item, MarketIntel, config, dollars

US_MARKETPLACE = "ATVPDKIKX0DER"
_KEYS = ("SP_API_CLIENT_ID", "SP_API_CLIENT_SECRET", "SP_API_REFRESH_TOKEN", "SP_API_SELLER_ID")


class AmazonError(RuntimeError):
    """Amazon can't be used, or it refused a request."""


class NotApprovedError(PermissionError):
    """A write was asked for without a valid approval."""


class Amazon(Protocol):
    def intel(self, asin: str) -> MarketIntel: ...
    def validate(self, sku: str, payload: dict[str, Any]) -> list[str]: ...
    def submit(self, sku: str, payload: dict[str, Any]) -> str: ...


class SellingPartnerApi:
    """The few Selling Partner API calls this needs. The login comes from the environment."""

    def __init__(self, transport: Any = None) -> None:
        import httpx  # only live runs need it

        if absent := [k for k in _KEYS if not os.environ.get(k)]:
            raise AmazonError(f"A live run needs these settings: {', '.join(absent)}.")
        self._errors = httpx.HTTPError
        self._seller = os.environ["SP_API_SELLER_ID"]
        self._market = os.environ.get("SP_API_MARKETPLACE_ID", US_MARKETPLACE)
        self._http = httpx.Client(
            base_url="https://sellingpartnerapi-na.amazon.com", timeout=20, transport=transport
        )
        self._token = ""

    def _call(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        try:
            if not self._token:
                login = self._http.post(
                    "https://api.amazon.com/auth/o2/token",
                    data={
                        "grant_type": "refresh_token",
                        "refresh_token": os.environ["SP_API_REFRESH_TOKEN"],
                        "client_id": os.environ["SP_API_CLIENT_ID"],
                        "client_secret": os.environ["SP_API_CLIENT_SECRET"],
                    },
                )
                login.raise_for_status()
                self._token = login.json()["access_token"]
            reply = self._http.request(
                method, path, headers={"x-amz-access-token": self._token}, **kwargs
            )
            reply.raise_for_status()
            return reply.json()
        except (self._errors, KeyError, ValueError) as e:
            # The error's own text can hold the address or the login, so give only its kind.
            code = getattr(getattr(e, "response", None), "status_code", None)
            raise AmazonError(
                f"Amazon didn't answer as expected ({code or type(e).__name__})."
            ) from None

    def intel(self, asin: str) -> MarketIntel:
        uri = "/products/pricing/2022-05-01/items/competitiveSummary"
        ask = {
            "asin": asin,
            "marketplaceId": self._market,
            "includedData": ["featuredBuyingOptions", "lowestPricedOffers"],
            "method": "GET",
            "uri": uri,
        }
        prices = self._call("POST", f"/batches{uri}", json={"requests": [ask]})
        ranks = self._call(
            "GET",
            f"/catalog/2022-04-01/items/{asin}",
            params={"marketplaceIds": self._market, "includedData": "salesRanks"},
        )
        body = (prices.get("responses") or [{}])[0].get("body") or {}
        featured = [
            _cents(offer.get("listingPrice"))
            for option in body.get("featuredBuyingOptions") or []
            for offer in option.get("segmentedFeaturedOffers") or []
        ]
        fba = [
            _cents(offer.get("listingPrice"))
            for group in body.get("lowestPricedOffers") or []
            for offer in group.get("offers") or []
            if offer.get("fulfillmentType") == "AFN"
        ]
        rank = [
            r["rank"]
            for s in ranks.get("salesRanks") or []
            for r in s.get("displayGroupRanks") or []
            if r.get("rank")
        ]
        return MarketIntel(
            source="Amazon Selling Partner API",
            as_of=datetime.now(UTC).date(),
            asin=asin,
            buy_box_cents=next((c for c in featured if c), None),
            lowest_fba_cents=min((c for c in fba if c), default=None),
            best_seller_rank=min(rank, default=None),
        )

    def by_barcode(self, barcode: str) -> list[dict[str, Any]]:
        """Amazon's catalog entries for one UPC or EAN."""
        code = re.sub(r"\D", "", barcode)
        if not 8 <= len(code) <= 14:
            raise AmazonError("Give a barcode of 8 to 14 digits.")
        reply = self._call(
            "GET",
            "/catalog/2022-04-01/items",
            params={
                "identifiers": code,
                "identifiersType": "UPC" if len(code) <= 12 else "EAN",
                "marketplaceIds": self._market,
                "includedData": "summaries,salesRanks,images",
            },
        )
        found = []
        for item in reply.get("items") or []:
            about = (item.get("summaries") or [{}])[0]
            ranks = [
                {"category": r.get("title"), "rank": r["rank"]}
                for s in item.get("salesRanks") or []
                for r in s.get("displayGroupRanks") or []
                if r.get("rank")
            ]
            photos = [i["link"] for g in item.get("images") or [] for i in g.get("images") or []]
            found.append(
                {
                    "asin": item.get("asin"),
                    "title": about.get("itemName"),
                    "brand": about.get("brand"),
                    "sales_ranks": ranks,
                    "image_url": photos[0] if photos else None,
                }
            )
        return found

    def _put(self, sku: str, payload: dict[str, Any], **extra: str) -> dict[str, Any]:
        return self._call(
            "PUT",
            f"/listings/2021-08-01/items/{self._seller}/{sku}",
            params={"marketplaceIds": self._market, **extra},
            json=payload,
        )

    def validate(self, sku: str, payload: dict[str, Any]) -> list[str]:
        """Amazon checks the listing without saving it. An empty list means it is valid."""
        reply = self._put(sku, payload, mode="VALIDATION_PREVIEW")
        issues = [i.get("message", "Unknown issue") for i in reply.get("issues") or []
                  if i.get("severity") == "ERROR"]  # fmt: skip
        if reply.get("status") != "VALID" and not issues:
            issues = [f"Amazon answered {reply.get('status', 'nothing')}."]
        return issues

    def submit(self, sku: str, payload: dict[str, Any]) -> str:
        return str(self._put(sku, payload).get("status", "UNKNOWN"))


def _cents(price: dict[str, Any] | None) -> int | None:
    if not price or price.get("currencyCode") != "USD" or not price.get("amount"):
        return None
    return round(float(price["amount"]) * 100)


def listing(item: Item, copy: Copy) -> dict[str, Any]:
    """The body for ``putListingsItem``. Facts we don't have are left out, not filled in."""
    limits, s = config()["amazon"], item.seller
    market = os.environ.get("SP_API_MARKETPLACE_ID", US_MARKETPLACE)

    def text(value: str) -> list[dict[str, str]]:
        return [{"value": value, "language_tag": "en_US", "marketplace_id": market}]

    title = item.product.label
    if s.brand and s.brand.lower() not in title.lower():
        title = f"{s.brand} {title}"
    title = re.sub(r"[!$?_{}^¬¦‡*]", "", title)  # characters Amazon refuses in a title
    attributes: dict[str, Any] = {
        "item_name": text(title[: limits["max_title"]]),
        "bullet_point": [text(b)[0] for b in copy.bullets[: limits["max_bullets"]]],
        "product_description": text(" ".join([copy.description, *item.warnings])),
        "condition_type": [{"value": "new_new", "marketplace_id": market}],
    }
    if s.brand:
        attributes["brand"] = text(s.brand)
    if s.gtin:
        attributes["externally_assigned_product_identifier"] = [
            {"type": "gtin", "value": s.gtin.zfill(14), "marketplace_id": market}
        ]
    if s.price_cents:
        amount = float(dollars(s.price_cents))
        attributes["purchasable_offer"] = [
            {
                "currency": "USD",
                "our_price": [{"schedule": [{"value_with_tax": amount}]}],
                "marketplace_id": market,
            }
        ]
    return {
        "productType": s.product_type,
        "requirements": "LISTING",
        "attributes": attributes,
    }


def approval_code(listings: dict[str, dict[str, Any]]) -> str:
    """A short code for these exact drafts."""
    return hashlib.sha256(json.dumps(listings, sort_keys=True).encode()).hexdigest()[:16]


def send(
    listings: dict[str, dict[str, Any]], amazon: Amazon, code: str = "", approver: str = ""
) -> dict[str, str]:
    """Send approved drafts. Amazon checks every one first, and one error stops them all."""
    if not listings:
        raise NotApprovedError("No draft is ready to send.")
    if len(approver.strip()) < 2:
        raise NotApprovedError("Give the name of the person who approved these drafts.")
    if code != approval_code(listings):
        raise NotApprovedError("The approval code doesn't match these drafts. Read them again.")
    errors = {sku: found for sku, p in listings.items() if (found := amazon.validate(sku, p))}
    if errors:
        raise AmazonError(
            "Nothing was sent. " + " ".join(f"{k}: {'; '.join(v)}" for k, v in errors.items())
        )
    sent: dict[str, str] = {}
    for sku, payload in listings.items():
        try:
            sent[sku] = amazon.submit(sku, payload)
        except AmazonError as e:  # some may be live already, so report each one
            sent[sku] = f"FAILED: {e}"
    return sent
