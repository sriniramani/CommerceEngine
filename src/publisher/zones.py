"""The six places a product can appear, each as a file. Everything here is a draft.

1. The website, with matching structured data    4. Ads, held to a profit floor
2. Marketplaces                                  5. Creator briefs, with paid-post disclosure
3. Search and AI answers                         6. Feeds for AI shopping agents
"""

from __future__ import annotations

import json
import re
from typing import Any

from markupsafe import Markup

from src.catalog.store import Catalog
from src.publisher import amazon
from src.publisher.brand import BrandProfile, look
from src.publisher.content import Copy
from src.publisher.image_prompts import for_product
from src.publisher.items import MOCK_NEED, Item, SellerInfo, config, dollars
from src.studio.agents import PALETTE
from src.studio.auditor import load_rules
from src.studio.renderer import MATERIAL_ID_PENDING, _env, disclaimers, relative_path

UCP_VERSION = "2026-08-25"
_ACP_LIMITS = {"title": 150, "description": 5000}


def _json(value: Any) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False) + "\n"


def _script(value: Any) -> Markup:
    """JSON that can't close the script tag it sits in."""
    text = json.dumps(value, ensure_ascii=False)
    return Markup(text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026"))


def _filled(row: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in row.items() if v is not None}


# --- Zone 1: website ----------------------------------------------------------------------


def _url(site: str, item: Item) -> str | None:
    return f"{site}/items/{item.number}.html" if site else item.seller.page_url


def graph_for(item: Item, copy: Copy, catalog: Catalog, site: str) -> list[dict[str, Any]]:
    """Schema.org facts for one page. Google shows no rich result for the questions any more
    (since May 2026), but other readers can still use them."""
    p, s = item.product, item.seller
    s = SellerInfo() if s.mock else s  # demo values never go on a web page
    url = _url(site, item) if site else s.page_url
    base = url or f"items/{item.number}.html"
    offer = {
        "@type": "Offer",
        "price": dollars(p.price_cents),
        "priceCurrency": "USD",
        "url": url,
        "availability": s.availability
        and f"https://schema.org/{'InStock' if s.availability == 'in_stock' else 'OutOfStock'}",
        "description": "Catalog price for plan members",
    }
    facts = {
        "Active ingredients": item.contents.text,
        "Strength": p.strength,
        "Package": p.packaging,
    }
    picture = relative_path(p.item_number)
    return [
        _filled(
            {
                "@type": "Product",
                "@id": f"{base}#product",
                "name": p.name,
                "sku": p.item_number,
                "gtin": s.gtin,
                "mpn": s.mpn,
                "brand": {"@type": "Brand", "name": s.brand} if s.brand else None,
                "category": p.category,
                "description": copy.description,
                "image": s.image_url or (f"{site}/{picture}" if site and picture else None),
                "offers": _filled(offer),
                "additionalProperty": [
                    {"@type": "PropertyValue", "name": k, "value": v} for k, v in facts.items() if v
                ],
            }
        ),
        {
            "@type": "FAQPage",
            "@id": f"{base}#questions",
            "mainEntity": [
                {
                    "@type": "Question",
                    "name": a.question,
                    "acceptedAnswer": {"@type": "Answer", "text": a.answer},
                }
                for a in copy.answers + copy.concerns
            ],
        },
    ]


def _site(
    items: list[Item],
    copies: dict[str, Copy],
    catalog: Catalog,
    site: str,
    profile: BrandProfile | None = None,
) -> dict[str, str]:
    page = _env.get_template("product_page.html.j2")
    palette, fonts = look(profile, PALETTE) if profile else (PALETTE, {})
    shared = {
        "d": catalog.data,
        "palette": palette,
        "fonts": fonts,
        "legal": disclaimers(catalog),
        "material_line": MATERIAL_ID_PENDING,
        "order": catalog.fact("fact:order_online").quote,
        "draft": True,
    }
    files, whole = {}, []
    for item in items:
        copy = copies[item.number]
        nodes = graph_for(item, copy, catalog, site)
        whole += nodes
        files[f"items/{item.number}.html"] = page.render(
            **shared,
            title=copy.title,
            meta=copy.meta,
            url=f"{site}/items/{item.number}.html" if site else "",
            graph=_script({"@context": "https://schema.org", "@graph": nodes}),
            copy=copy,
            p=item.product,
            warnings=item.warnings,
            image=lambda n: f"../{relative_path(n)}" if relative_path(n) else "",
        )
    d = catalog.data
    listing = {
        "@type": "ItemList",
        "itemListElement": [
            _filled({"@type": "ListItem", "position": n, "name": i.product.name,
                     "url": None if i.seller.mock and not site else _url(site, i)})
            for n, i in enumerate(items, 1)
        ],
    }  # fmt: skip
    heading = f"{d.brand} {d.plan_year} OTC items"
    names = ", ".join(i.product.name for i in items)
    files["index.html"] = page.render(
        **shared,
        title=heading,
        meta=f"{heading}: {names}."[:300],
        heading=heading,
        url=f"{site}/index.html" if site else "",
        graph=_script({"@context": "https://schema.org", "@graph": [listing]}),
        copy=None,
        items=items,
        image=relative_path,
    )
    files["jsonld_graph.json"] = _json(
        {"@context": "https://schema.org", "@graph": [listing, *whole]}
    )
    return files


# --- Zones 2 to 6 -------------------------------------------------------------------------


def _marketplace(item: Item, copy: Copy) -> dict[str, Any]:
    s = item.seller
    return _filled(
        {
            "sku": item.number,
            "title": item.product.label,
            "description": " ".join([copy.description, *item.warnings]),
            "bullets": copy.bullets,
            "category": item.product.category,
            "brand": s.brand,
            "barcode": s.gtin,
            "price": f"{dollars(s.price_cents)} USD" if s.price_cents else None,
        }
    )


def _amazon(item: Item, copy: Copy) -> dict[str, Any]:
    shop_answers = [a for a in copy.answers + copy.concerns if not a.own_site_only]
    return {
        "listing": amazon.listing(item, copy),
        "a_plus": {
            "heading": copy.heading,
            "body": " ".join([copy.description, *item.warnings]),
            "questions": [{"question": a.question, "answer": a.answer} for a in shop_answers],
        },
    }


def _google(item: Item, copy: Copy, site: str) -> dict[str, Any]:
    p, s = item.product, item.seller
    # identifier_exists is left out: "no" is only for products known to have no barcode.
    return _filled(
        {
            "id": p.item_number,
            "title": p.label,
            "description": " ".join([copy.description, *item.warnings]),
            "link": _url(site, item),
            "image_link": s.image_url,
            "availability": s.availability,
            "price": f"{dollars(p.price_cents)} USD",
            "condition": "new",
            "brand": s.brand,
            "gtin": s.gtin,
            "mpn": s.mpn,
        }
    )


def _acp(item: Item, copy: Copy, brand: str, site: str) -> dict[str, Any]:
    p, s = item.product, item.seller
    description = " ".join([copy.description, *item.warnings])
    return _filled(
        {
            "item_id": p.item_number,
            "title": p.label[: _ACP_LIMITS["title"]],
            "description": description[: _ACP_LIMITS["description"]],
            "url": _url(site, item),
            "brand": s.brand,
            "seller_name": brand,
            "image_url": s.image_url,
            "availability": s.availability or "unknown",
            "price": f"{dollars(p.price_cents)} USD",
            "target_countries": ["US"],
            "gtin": s.gtin,
            # Agents may show an item once it is released. They may never sell it: age, allergy
            # and pilot checks happen only in our own checkout.
            "is_eligible_search": s.may_sell and not s.mock,
            "is_eligible_checkout": False,
        }
    )


def ad_plan(item: Item) -> dict[str, Any]:
    """The most a click may cost while the profit floor holds. No bid is ever sent."""
    s, rules = item.seller, config()["ads"]
    words = [item.product.name, *item.contents.names, item.product.category]
    banned = [r["pattern"] for r in load_rules()["prohibited"]]
    supplied = item.market.top_keywords if item.market else []
    words += [w for w in supplied if not any(re.search(b, w, re.I) for b in banned)]
    keywords = list(dict.fromkeys(re.sub(r"[^\w\s-]", " ", w).lower().strip() for w in words))
    plan: dict[str, Any] = {
        "keywords": [" ".join(k.split()) for k in keywords],
        "negative_keywords": rules["negative_keywords"],
        "audience": "Search words only. No list built from health or member data.",
        "profit_floor_pct": rules["margin_floor_pct"],
        "mock_values": s.mock,
    }
    needs = ["price_cents", "cost_cents", "fee_cents", "conversion_rate"]
    if absent := item.missing(needs):
        return {**plan, "status": "BLOCKED", "reason": f"We need {', '.join(absent)}."}
    room = s.price_cents - s.cost_cents - s.fee_cents
    room -= -(-s.price_cents * rules["margin_floor_pct"] // 100)  # rounded up
    click = min(int(max(room, 0) * s.conversion_rate), rules["max_cost_per_click_cents"])
    if click < 1:
        return {**plan, "status": "BLOCKED", "reason": "Ads would break the profit floor."}
    return {
        **plan,
        "status": "DRAFT",
        "max_ad_cost_per_order_cents": room,
        "max_cost_per_click_cents": click,
        "target_ad_share_of_sales_pct": round(100 * room / s.price_cents, 1),
    }


def _creator(item: Item, copy: Copy, brand: str) -> dict[str, Any]:
    rules = config()["creators"]
    return {
        "disclosure": rules["disclosure"].format(brand=brand),
        "say": copy.bullets,
        "show": item.warnings,
        "rules": rules["rules"],
    }


def _position(item: Item) -> dict[str, Any]:
    """Where our price stands. For staff only: the plan may not advertise savings."""
    m = item.market
    if m is None:
        return {"status": "UNAVAILABLE", "reason": "No Amazon login or market file was given."}
    ours = item.seller.price_cents or item.product.price_cents
    others = {
        "buy_box": m.buy_box_cents,
        "lowest_fba": m.lowest_fba_cents,
        "category_average": m.category_average_cents,
    }
    return {
        "status": "AVAILABLE",
        **m.model_dump(mode="json"),
        "our_price_cents": ours,
        "our_price_minus": {k: ours - v for k, v in others.items() if v},
    }


def market_report(items: list[Item]) -> dict[str, Any]:
    return {i.number: _position(i) for i in items}


def build(
    items: list[Item],
    copies: dict[str, Copy],
    catalog: Catalog,
    site: str = "",
    brand: str = "",
    profile: BrandProfile | None = None,
) -> dict[str, str]:
    """Every file of the kit, by path."""
    site, brand = site.rstrip("/"), brand or catalog.data.brand
    needs = config()["channels"]

    def channel(name: str, make: Any) -> str:
        rows = []
        for item in items:
            wanted = [n for n in needs[name] if not (n == "page_url" and _url(site, item))]
            absent = item.missing(wanted) + ([MOCK_NEED] if item.seller.mock else [])
            rows.append(
                {
                    "item": item.number,
                    "ready": not absent,
                    "missing": absent,
                    "mock_values": item.seller.mock,
                    "draft": make(item, copies[item.number]),
                }
            )
        return _json({"channel": name, "status": "DRAFT", "items": rows})

    def simple(name: str, make: Any) -> str:
        rows = [{"item": i.number, **make(i, copies[i.number])} for i in items]
        return _json({"channel": name, "status": "DRAFT", "items": rows})

    files = _site(items, copies, catalog, site, profile)
    if profile:
        images = profile.image_generation_template
        files["image_prompts.json"] = _json(
            {
                "status": "DRAFT",
                "template": images.model_dump(),
                "items": [
                    {"item": i.number, "prompts": for_product(images, i.product)} for i in items
                ],
            }
        )
    files["catalog_manifest.json"] = _json(
        {"source": catalog.data.source_doc, "source_sha256": catalog.data.source_sha256,
         "products": [i.manifest() for i in items]}
    )  # fmt: skip
    files["channels/amazon.json"] = channel("amazon", _amazon)
    for name in ("walmart", "target_plus", "shopify"):
        files[f"channels/{name}.json"] = channel(name, _marketplace)
    files["channels/google_merchant.json"] = channel(
        "google_merchant", lambda i, c: _google(i, c, site)
    )
    files["channels/answer_engines.json"] = simple(
        "answer_engines",
        lambda i, c: {
            "page": _url(site, i),
            "summary": c.meta,
            "questions": [{"question": a.question, "answer": a.answer} for a in c.answers],
            "warnings": i.warnings,
        },
    )
    files["channels/ads.json"] = simple("ads", lambda i, _: ad_plan(i))
    files["channels/creators.json"] = simple("creators", lambda i, c: _creator(i, c, brand))
    files["channels/acp_feed.json"] = channel("acp_feed", lambda i, c: _acp(i, c, brand, site))
    # Goes at /.well-known/ucp. It offers no service, because we have no checkout for agents.
    files["channels/ucp_profile.json"] = _json(
        {"ucp": {"version": UCP_VERSION, "services": {}, "payment_handlers": {}}}
    )
    return files
