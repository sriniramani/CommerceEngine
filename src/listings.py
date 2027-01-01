"""The step between the catalog and every sales channel: one product page for each SKU.

    python -m src.listings          # write product-listing-enhancer/data/catalog.json again

The pages are made in ``product-listing-enhancer/`` (TypeScript). This file gives that program its
products, and gives the publisher the pages a person has approved.

``directions`` reads how much a label says to take. It gives an answer only when the label leaves
no doubt. Loading phases, amounts for children and unclear wording give None, and the page then
shows no amount at all.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

from src.products import Listing, get_products
from src.supplements.models import Supplement, get_guide, get_inventory

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "product-listing-enhancer"
CATALOG = APP / "data" / "catalog.json"

_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
_N = r"(\d+(?:\.\d+)?|one|two|three|four|five|six)"
_KIND = (
    r"(?:(?:vegetarian|vegetable|veggie|veg|chewable|delayed[- ]release|mini|quick) )*"
    r"(capsule|cap|vegcap|veg ?cap|tablet|caplet|softgel|gumm(?:y|ies?)|chewable|lozenge|scoop|"
    r"serving|packet|stick)s?"
)
_TO = r"(?: ?(?:-|–|to|or) ?"
_TAKE = re.compile(rf"\b{_N}{_TO}{_N})? {_KIND}\b", re.I)
_TIMES = re.compile(
    rf"\b(?:{_N}{_TO}{_N})? ?(?:times|x)|(once)|(twice))(?: (?:a|per|each))? ?(?:day|daily)\b", re.I
)
_DAILY = re.compile(
    r"\bdaily\b|\b(?:a|per|each|every) day\b|\bbefore bed(?:time)?\b|\bin one day\b", re.I
)
_MOST = re.compile(
    rf"(?:do not exceed|no more than|not take more than) {_N} {_KIND}"
    r"(?: (?:per|a|in one|daily|in a)\b)",
    re.I,
)
_LEFT = re.compile(r"(?:exceed|more than) (?:\d|one|two|three|four)", re.I)  # a limit we missed
# Wording that makes one fixed amount wrong, or that we don't try to work out.
_UNCLEAR = re.compile(
    r"loading|phase|\bday \d|child|kids|\bage[sd]?\b|years|pounds|\blbs?\b|\bkg\b|body ?weight|"
    r"aggressive|increase|gradually|first week|weeks?\b|workout|training|divided|additional|"
    r"another|second|maintenance|sublingual|as needed|hours",
    re.I,
)


def _number(text: str) -> float:
    return _WORDS.get(text.lower()) or float(text)


def _kind(word: str) -> str:
    word = word.lower().replace(" ", "")
    if word in ("vegcap", "cap"):
        return "capsule"
    return "gummy" if word.startswith("gumm") else word


def directions(text: str, serving_size: str, warnings: str = "") -> dict[str, float] | None:
    """Servings a day as the label gives them: least, most, and the label's own daily limit."""
    text = re.sub(r"\s+", " ", text.replace("(", " ").replace(")", " ")).strip()
    limits = [
        (_number(m[1]), _kind(m[2])) for m in _MOST.finditer(f"{text} {serving_size} {warnings}")
    ]
    plain = _MOST.sub(" ", text)
    if _UNCLEAR.search(plain):
        return None
    amounts = {(m[1], m[2], _kind(m[3])) for m in _TAKE.finditer(plain)}
    times = {m.groups() for m in _TIMES.finditer(plain)}
    if len(amounts) != 1 or len(times) > 1 or not (times or _DAILY.search(plain)):
        return None
    low, high, kind = next(iter(amounts))
    a, b, once, twice = next(iter(times)) if times else ("1", None, None, None)
    often = (1.0, 1.0) if once else (2.0, 2.0) if twice else (_number(a), _number(b or a))
    least, most = _number(low) * often[0], _number(high or low) * often[1]
    each = _pieces(serving_size, kind)
    if not each or least > most or _LEFT.search(f"{plain} {_MOST.sub(' ', warnings)}"):
        return None
    limit = most / each
    if limits:
        sizes = [(n, _pieces(serving_size, k)) for n, k in limits]
        if not all(size for _, size in sizes):
            return None  # a limit in another unit: we can't tell which is stricter
        limit = min(n / size for n, size in sizes if size)
    if least / each > limit:
        return None
    return {"min": least / each, "max": min(most / each, limit), "dailyLimit": limit}


def _pieces(serving_size: str, kind: str) -> float | None:
    """How many of ``kind`` make one serving."""
    if kind == "serving":
        return 1
    found = {
        _number(m[1]) for m in _TAKE.finditer(serving_size) if _kind(m[3]) == kind and not m[2]
    }
    many = _TAKE.search(serving_size)
    if many and many[2]:
        return None
    return found.pop() if len(found) == 1 else None


def _per_container(p: Listing, size: str, serving: str) -> float | None:
    """Servings in the package. A powder counts only when both weights are printed in grams."""
    if p.servings:
        return p.servings
    pack, each = (re.search(r"([\d,.]+) grams?\b", t, re.I) for t in (size, serving))
    if not pack or not each:
        return None
    return round(float(pack[1].replace(",", "")) / float(each[1]), 1)


_CREATINE = {  # the quote is in brand-ai-growth-suite/data/evidence.json too
    "mgPerKg": 100,
    "ingredient": "Creatine",
    "goals": ["recovery", "performance"],
    "quote": "creatine supplementation is relatively well tolerated, especially at recommended "
    "dosages (i.e. 3-5 g/day or 0.1 g/kg of body mass/day)",
    "label": "Journal of the International Society of Sports Nutrition, 2021",
    "url": "https://pubmed.ncbi.nlm.nih.gov/33557850/",
}


def _creatine_mg(s: Supplement) -> float | None:
    rows = [i for i in s.ingredients if "creatine" in i.name.lower()]
    if len(rows) != 1 or len(s.ingredients) != 1:
        return None
    scale = {"g": 1000, "gram": 1000, "grams": 1000, "mg": 1}.get(rows[0].unit.lower())
    return float(rows[0].amount) * scale if scale else None


def _evidence(p: Listing) -> list[dict[str, str]]:
    guide = get_guide()
    rows: dict[str, dict[str, str]] = {}
    for key in p.guide:
        entry = guide.ingredients[key]
        for use in entry.uses:
            rows.setdefault(
                use.quote,
                {"ingredient": entry.name, "strength": use.evidence, "quote": use.quote,
                 "url": entry.url, "topic": guide.purposes[use.purpose].name},
            )  # fmt: skip
    return list(rows.values())


def _ask_first(p: Listing) -> list[str]:
    guide = get_guide()
    keys = {k for g in p.guide for k in guide.ingredients[g].caution}
    return [guide.people[k].name for k in guide.people if k in keys]


def _photo(p: Listing) -> str:
    """A path inside the repository, or the store's public picture."""
    if p.sku == "SUP-0064":
        return "ai-video-ads/apps/render-worker/assets/SUP-0064.png"
    if p.source == "catalog":
        path = f"data/catalog/images/{p.sku}.jpg"
        return path if (ROOT / path).exists() else ""
    return p.image_url


def record(p: Listing) -> dict[str, Any]:
    """One product in the shape of ``product-listing-enhancer/src/schemas/sku.ts``."""
    s = get_inventory().get(p.sku)
    limits = get_guide().limits
    out: dict[str, Any] = {
        "sku": p.sku, "title": p.name, "brand": p.brand, "category": p.category,
        "kind": "supplement" if p.supplement else "otc", "size": p.size,
        "priceCents": p.price_cents, "image": _photo(p), "blocked": p.blocked,
        "forChildren": p.for_children, "warnings": [w for w in (p.warnings, p.california) if w],
        "evidence": _evidence(p), "askFirst": _ask_first(p),
        "limits": [
            {"nutrient": n, "perServingMg": mg, "limitMg": limits[n]}
            for n, mg in sorted(p.amounts.items())
        ],
    }  # fmt: skip
    if s is None:
        out |= {
            "priceSource": "HealthSpring 2026 OTC booklet", "inStock": None,
            "ingredients": [{"name": n, "amount": None, "unit": ""} for n in p.ingredients],
            "sources": [{"id": "label", "label": "HealthSpring 2026 OTC booklet", "url": ""}],
        }  # fmt: skip
        return out
    use = None if p.for_children else directions(s.suggested_use, s.serving_size, s.precautions)
    mg = _creatine_mg(s)
    return out | {
        "priceSource": f"{s.store}, {s.price_date}", "inStock": s.in_stock,
        "productUrl": s.product_url, "gtin": s.barcode, "servingSize": s.serving_size,
        "servingsPerContainer": _per_container(p, s.size, s.serving_size),
        "ingredients": [
            {"name": i.name, "amount": _amount(i.amount), "unit": i.unit,
             "dailyValue": i.daily_value or None}
            for i in s.ingredients
        ],
        "otherIngredients": s.other_ingredients, "directions": s.suggested_use,
        "servingRules": use, "weightRule": _CREATINE | {"mgPerServing": mg} if mg else None,
        "labelMarks": s.label_marks,
        "sources": [
            {"id": "label", "label": f"Product label, NIH label database no. {s.label_id}",
             "url": s.label_url},
            {"id": "store", "label": f"{s.store}, read on {s.price_date}", "url": s.product_url},
        ],
    }  # fmt: skip


def _amount(text: str) -> float | None:
    digits = text.replace(",", "")
    return float(digits) if re.fullmatch(r"\d+(?:\.\d+)?|\.\d+", digits) else None


def export(path: Path = CATALOG) -> int:
    """One line for each product, so a change in the source shows as a small change here."""
    rows = [json.dumps(record(p), ensure_ascii=False) for p in get_products().items.values()]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("[\n" + ",\n".join(rows) + "\n]\n", encoding="utf-8", newline="\n")
    return len(rows)


def _folder() -> Path:
    return Path(os.environ.get("PRODUCT_PAGES") or APP / "output")


def approved_page(sku: str) -> dict[str, Any] | None:
    """The page a person approved, or None. A page changed after the approval doesn't count."""
    if not re.fullmatch(r"[A-Za-z0-9-]{1,40}", sku):
        return None
    try:
        saved = json.loads((_folder() / sku / "product.json").read_text(encoding="utf-8"))
        review = json.loads((_folder() / sku / "review.json").read_text(encoding="utf-8"))
        html = (_folder() / sku / "index.html").read_bytes()
        data = (_folder() / sku / "product.json").read_bytes()
    except (OSError, ValueError):
        return None
    seal = hashlib.sha256(data + html).hexdigest()
    if review.get("status") != "approved" or review.get("sha256") != seal:
        return None
    return {"page": saved["page"], "reviewer": review["reviewer"], "at": review["at"]}


def page_copy(sku: str) -> dict[str, Any] | None:
    """What a sales channel may take from an approved page. Prices stay out: each channel has its
    own, and the page's price belongs to the store or the booklet."""
    if (approved := approved_page(sku)) is None:
        return None
    page = approved["page"]
    sources = {s["id"]: s["url"] for s in page["sources"]}
    return {
        "approved_by": approved["reviewer"],
        "approved_at": approved["at"],
        "headline": page["hero"]["headline"],
        "summary": page["hero"]["subheadline"],
        "benefits": [
            {"claim": c["text"], "source": sources.get(c["sourceId"], "")}
            for c in page["hero"]["keyBenefits"]
        ],
        "questions": [
            {"question": f["question"], "answer": f["answer"]}
            for f in page["faq"]
            if "$" not in f["answer"]
        ],
    }


if __name__ == "__main__":
    print(f"{export()} products in {CATALOG.relative_to(ROOT)}")
