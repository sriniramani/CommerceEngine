"""Build the supplement inventory from public sources. Nothing is typed in or guessed.

    python -m src.supplements.build --work FOLDER [--amazon export.csv]

1. Each store's public product list gives the name, price, photo and stock.
2. Each product's page gives its barcode.
3. The same barcode in the NIH Dietary Supplement Label Database gives the ingredients, directions
   and warnings printed on the label. A product with no exact match is left out.
4. Every quote in guide.yaml must appear word for word on its NIH page, or the build stops.

Downloads are kept in FOLDER, so a second run is quick. ``--amazon`` takes a CSV you exported from
an Amazon data service (columns ``asin`` and ``upc``) and adds an ASIN where the barcode is equal.
The list is not a sales ranking: no free source publishes one. ``store_best_seller`` marks items in
a store's own best-seller collection, and those are chosen first.
"""

from __future__ import annotations

import argparse
import csv
import html
import io
import json
import re
import time
import urllib.parse
import urllib.request
import zipfile
from collections import Counter, defaultdict
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from typing import Any

from src.supplements.claims import allowed_claims
from src.supplements.models import (
    DATA_DIR,
    Guide,
    Inventory,
    LabelIngredient,
    Supplement,
    get_inventory,
    load_guide,
)

LABELS_URL = "https://api.ods.od.nih.gov/dsld/s3/data/DSLD-full-database-CSV.zip"
AGENT = {"User-Agent": "Mozilla/5.0 (compatible; supplement-catalog-builder/1.0)"}
PAGE_SIZE, SECONDS_BETWEEN_CALLS = 250, 0.5
# store: (best-seller collection, pages to read, products to look up)
STORES = {
    "www.swansonvitamins.com": ("bestsellers", 10, 520),
    "www.naturemade.com": ("best-sellers", 3, 300),
    "www.naturewise.com": ("best-sellers", 3, 300),
    "www.doctorsbest.com": ("best-sellers", 3, 300),
    "www.jarrow.com": ("best-sellers", 3, 300),
    "www.solaray.com": ("bestsellers", 4, 300),
    "www.naturesway.com": ("best-sellers", 4, 300),
    "www.nutricost.com": ("best-sellers", 4, 300),
    "www.bulksupplements.com": ("top-sellers", 2, 300),
    "www.olly.com": ("best-sellers", 1, 300),
    "goli.com": ("", 2, 300),
    "www.megafood.com": ("best-sellers", 2, 300),
    "www.newchapter.com": ("best-sellers", 2, 300),
    "www.naturesbounty.com": ("", 2, 300),
    "www.naturesplus.com": ("", 3, 300),
    "www.bluebonnetnutrition.com": ("best-sellers", 3, 300),
    "www.doublewoodsupplements.com": ("best-sellers", 2, 300),
}
# Left out: ingredients with serious warnings, hormones, and products sold for sex or as drugs.
LEFT_OUT = re.compile(
    r"yohimb|kava\b|ephedra|kratom|\bdhea\b|pregnenolone|cannabi|\bcbd\b|hemp extract|"
    r"colloidal silver|lithium|horny goat|epimedium|testosterone|bitter orange|synephrine|"
    r"phenibut|tianeptine|comfrey|aristoloch|pennyroyal|usnic|homeopath",
    re.I,
)
# Ingredients the FDA has said do not belong in a supplement. The pattern is run on ingredients.
FDA_CONCERNS = {
    "ephedra": r"\bephedr\w+|\bma[- ]?huang",
    "kratom": r"\bkratom|mitragyn\w+",
    "cannabidiol (CBD)": r"\bcannabidiol|\bcbd\b",
    "phenibut": r"\bphenibut",
    "tianeptine": r"\btianeptine",
    "DMAA": r"\bdmaa\b|dimethylamylamine|methylhexan\w+",
    "DMHA": r"\bdmha\b|octodrine|dimethylhexylamine",
    "BMPEA": r"\bbmpea\b|methylphenethylamine",
    "methylsynephrine": r"methylsynephrine|oxilofrine",
    "picamilon": r"\bpicamilon",
    "vinpocetine": r"\bvinpocetin",
    "SARMs": r"\bsarms?\b|ostarine|ligandrol|\brad[- ]?140\b",
}
# Rows of the Supplement Facts panel that are not ingredients.
PANEL = re.compile(
    r"^(calories|total |saturated|trans |polyunsat|monounsat|cholesterol|sodium$|sugars?$|added "
    r"sugars?|dietary fiber$|soluble fiber$|insoluble|includes |protein$|sugar alcohol|fat$)",
    re.I,
)
CHILDREN = re.compile(
    r"\b(kids?|child(?:ren)?'?s?|infants?|baby|toddlers?|teens?|junior|\w+kidz)\b", re.I
)
DIET = re.compile(
    r"\b(vegan|vegetarian|gluten[- ]free|non[- ]gmo|dairy[- ]free|soy[- ]free|sugar[- ]free|"
    r"kosher|halal|usda organic|certified organic|nsf[^.;,]{0,30}|usp verified)\b",
    re.I,
)


class BuildError(ValueError):
    pass


def digits(code: object) -> str:
    """A barcode without spaces or leading zeros, so 12- and 13-digit forms compare equal."""
    return re.sub(r"\D", "", str(code or "")).lstrip("0")


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text or ""))).strip()


def count(text: str) -> str:
    """NIH writes "1 Capsule(s)". Say "1 Capsule" and "60 Capsules"."""
    text = re.sub(r"(?<![\d.])1 ([^;,/]*?)\(s\)", r"1 \1", clean(text))
    return text.replace("(s)", "s")


def form(text: str) -> str:
    text = clean(re.sub(r"\[.*?\]", "", text))
    return "" if text.lower().startswith("other") else text


def concerns(names: str) -> list[str]:
    return [k for k, pattern in FDA_CONCERNS.items() if re.search(pattern, names, re.I)]


def fetch(url: str, timeout: int = 40) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=timeout) as r:
        return r.read()


def read_store(store: str, work: Path) -> None:
    """Save a store's product list and the barcodes of its products, at two calls a second."""
    listing, codes = work / f"{store}.json", work / f"codes_{store}.txt"
    collection, pages, lookups = STORES[store]
    if not listing.exists():
        best: list[int] = []
        if collection:
            url = f"https://{store}/collections/{collection}/products.json?limit={PAGE_SIZE}"
            best = [p["id"] for p in json.loads(fetch(url))["products"]]
        products: list[dict[str, Any]] = []
        for page in range(1, pages + 1):
            time.sleep(1)
            url = f"https://{store}/products.json?limit={PAGE_SIZE}&page={page}"
            found = json.loads(fetch(url))["products"]
            products += found
            if len(found) < PAGE_SIZE:
                break
        listing.write_text(json.dumps({"best": best, "products": products}), encoding="utf-8")
    if codes.exists():
        return
    data = json.loads(listing.read_text(encoding="utf-8"))
    best_ids, seen, out = set(data["best"]), set(), {}
    for p in sorted(data["products"], key=lambda p: p["id"] not in best_ids):
        if p["id"] in seen or not p["variants"] or "bundle" in p["title"].lower():
            continue
        seen.add(p["id"])
        if len(seen) > lookups:
            break
        time.sleep(SECONDS_BETWEEN_CALLS)
        try:
            url = f"https://{store}/products/{urllib.parse.quote(p['handle'])}.js"
            found = json.loads(fetch(url))["variants"]
        except (OSError, ValueError):
            continue
        out[p["id"]] = [
            [v["id"], v.get("barcode"), v["price"], v["available"], v["title"]] for v in found
        ]
    codes.write_text(json.dumps(out), encoding="utf-8")


def rows(archive: zipfile.ZipFile, table: str) -> Iterator[dict[str, str]]:
    csv.field_size_limit(10**8)
    for name in archive.namelist():
        if f"/{table}_" in name:
            with archive.open(name) as f:
                text = io.TextIOWrapper(f, "utf-8-sig", newline="")
                yield from csv.DictReader(text)


def read_labels(path: Path, wanted: set[str]) -> dict[str, dict[str, Any]]:
    """Labels on the market whose barcode is wanted, newest first where a barcode repeats."""
    labels: dict[str, dict[str, Any]] = {}
    with zipfile.ZipFile(path) as z:
        for r in rows(z, "ProductOverview"):
            code = digits(r["Bar Code"])
            if code in wanted and r["Market Status"] == "On Market":
                old = labels.get(code)
                if old is None or r["Date Entered into DSLD"] > old["Date Entered into DSLD"]:
                    labels[code] = dict(r)
        by_id = {r["DSLD ID"]: r for r in labels.values()}
        for r in by_id.values():
            r.update(facts=[], statements=defaultdict(list), other="")
        for r in rows(z, "DietarySupplementFacts"):
            if (label := by_id.get(r["DSLD ID"] or "")) and r["Ingredient"]:
                label["facts"].append(r)
        for r in rows(z, "LabelStatements"):
            if (label := by_id.get(r["DSLD ID"] or "")) and r["Statement"]:
                label["statements"][r["Statement Type"]].append(clean(r["Statement"]))
        for r in rows(z, "OtherIngredients"):
            if label := by_id.get(r["DSLD ID"] or ""):
                label["other"] = clean(r["Other Ingredients"] or "")
    return labels


def guide_keys(names: list[str], guide: Guide) -> list[str]:
    """Guide entries named on the label. Whole words only, so "iron" is not found in "environ"."""
    text = " | ".join(names).lower()

    def found(match: str) -> bool:
        end = r"(?![a-z\d])" if match[-1].isdigit() else r"(?![a-z])"  # B1 is not in B12
        return bool(re.search(rf"(?<![a-z]){re.escape(match.lower())}{end}", text))

    return [k for k, entry in guide.ingredients.items() if any(map(found, entry.match))]


def ingredients(label: dict[str, Any]) -> list[LabelIngredient]:
    found: dict[str, LabelIngredient] = {}
    for r in label["facts"]:
        name = clean(r["Ingredient"])
        if PANEL.match(name) or name in found:
            continue
        found[name] = LabelIngredient(
            name=name,
            amount=clean(r["Amount Per Serving"]),
            unit=clean(r["Amount Per Serving Unit"]).replace("(s)", "s"),
            daily_value=clean(r["% Daily Value per Serving"]),
        )
    return list(found.values())


def candidates(work: Path) -> list[dict[str, Any]]:
    out = []
    for store in STORES:
        codes = work / f"codes_{store}.txt"
        if not codes.exists():
            continue
        data = json.loads((work / f"{store}.json").read_text(encoding="utf-8"))
        found, best = json.loads(codes.read_text(encoding="utf-8")), set(data["best"])
        for p in {p["id"]: p for p in data["products"]}.values():
            for _, code, price, available, title in found.get(str(p["id"]), []):
                if len(digits(code)) >= 9 and price and p["images"]:
                    out.append(
                        {
                            "store": store, "best": p["id"] in best, "code": digits(code),
                            "price": int(price), "in_stock": bool(available), "variant": title,
                            "handle": p["handle"], "image": p["images"][0]["src"].split("?")[0],
                            "title": f"{p['title']} | {title}",
                            "read": date.fromtimestamp(codes.stat().st_mtime).isoformat(),
                        }
                    )  # fmt: skip
    return out


_PLAIN_WORDS = set(
    "capsule capsules tablet tablets softgels powder gummies gummy liquid unflavored organic "
    "extract support supplement complex formula flavor high absorption natural strength with plus "
    "vitamin adult chewables mcg".split()
)


def same_item(name: str, brand: str, page: str) -> bool:
    """Whether a store's title can be the labelled product. Stores do list wrong barcodes."""
    if re.search(r"\bAM ?/ ?PM\b", page) and not re.search(r"\bPM\b", name):
        return False  # a kit, but the label covers half of it
    words = set(re.findall(r"[a-z]{3,}|[a-z]{1,2}\d+", name.lower().replace("-", "")))
    words -= _PLAIN_WORDS | set(re.findall(r"[a-z]{3,}", brand.lower()))
    page = page.lower()
    on_page = re.findall(r"[a-z0-9]+", f"{page} {page.replace('-', '')}")
    joined = "".join(on_page)
    return not words or any(
        any(p.startswith(w[:5]) for p in on_page) or (len(w) > 5 and w in joined) for w in words
    )


def pack_size(size: str, page: str) -> str:
    """The label's size, corrected to what the store's price buys.

    A two-pack carries the barcode of one bottle, and a barcode can outlive a change of count.
    """
    now = re.search(r"\| .*?\b(\d{2,3}) ?(?:ct|count|tablets|capsules|softgels)\b", page, re.I)
    if now and re.match(r"\d+ (?!ounce|gram|pound|milli|fl)", size, re.I):
        size = re.sub(r"^\d+", now[1], size)
    packs = re.search(r"\b(\d)-?pack\b", page, re.I)
    return f"{packs[1]} packs of {size}" if packs and int(packs[1]) > 1 else size


def choose(found: list[Supplement], size: int) -> list[Supplement]:
    """Best sellers first, then in-stock items, taking turns between main ingredients."""
    groups: dict[str, list[Supplement]] = defaultdict(list)
    for p in sorted(found, key=lambda p: (not p.store_best_seller, not p.in_stock, p.title)):
        groups[p.guide[0] if p.guide else "other"].append(p)
    picked = [p for p in found if p.store_best_seller][:size]
    taken = {p.barcode for p in picked}
    waiting = {k: [p for p in v if p.barcode not in taken] for k, v in groups.items()}
    while len(picked) < size and any(waiting.values()):
        for key in sorted(waiting, key=lambda k: -len(groups[k])):
            if waiting[key] and len(picked) < size:
                picked.append(waiting[key].pop(0))
    return sorted(picked, key=lambda p: (not p.store_best_seller, p.title.lower()))


def page_text(url: str, work: Path) -> str:
    path = work / (re.sub(r"\W+", "_", url) + ".html")
    if not path.exists():
        path.write_bytes(fetch(url))
        time.sleep(SECONDS_BETWEEN_CALLS)
    text = path.read_text(encoding="utf-8", errors="replace")
    text = re.sub(r"<(script|style|sup).*?</\1>", "", text, flags=re.S)
    return clean(re.sub(r"</?(?:a|em|i|strong|b|span)\b[^>]*>", "", text))


def verify_guide(guide: Guide, work: Path) -> int:
    """Raise unless every quote is on its page. Returns how many were checked."""
    checked = 0
    for key, entry in guide.ingredients.items():
        text = page_text(entry.url, work)
        for quote in [u.quote for u in entry.uses] + entry.risks:
            if clean(quote) not in text:
                raise BuildError(f"{key}: not on {entry.url}: {quote!r}")
            checked += 1
        if unknown := {u.purpose for u in entry.uses} - set(guide.purposes):
            raise BuildError(f"{key}: unknown purpose {unknown}")
        if unknown := set(entry.caution) - set(guide.people):
            raise BuildError(f"{key}: unknown caution {unknown}")
    return checked


def asins(path: Path | None) -> dict[str, str]:
    if path is None:
        return {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        found = {digits(r.get("upc")): (r.get("asin") or "").strip() for r in csv.DictReader(f)}
    return {k: v for k, v in found.items() if len(k) >= 9 and re.fullmatch(r"[A-Z0-9]{10}", v)}


NO_LABEL = "no NIH label with this barcode"
REPEAT = "repeat, no ingredients, or excluded for safety"
OTHER_ITEM = "the store's page is for another product"


def record(
    o: dict[str, Any], label: dict[str, Any], guide: Guide, asin: str | None = None
) -> Supplement | str:
    """One store offer joined to its NIH label, or why it is left out."""
    listed = ingredients(label)
    names = [i.name for i in listed]
    statements: dict[str, list[str]] = label["statements"]
    everything = " ".join([label["Product Name"], *names, *statements.get("Formulation", [])])
    if not names or LEFT_OUT.search(everything) or concerns(everything):
        return REPEAT
    if not same_item(label["Product Name"], label["Brand Name"], f"{o['title']} {o['handle']}"):
        return OTHER_ITEM
    said = [s for v in statements.values() for s in v]
    marks = {clean(m.group()).lower() for s in said for m in DIET.finditer(s)}
    return Supplement(
        sku="SUP-0000",
        name=clean(label["Product Name"]),
        brand=clean(label["Brand Name"]),
        form=form(label["Supplement Form [LanguaL]"]),
        size=pack_size(count(label["Net Contents"]), o["title"]),
        price_cents=o["price"],
        price_date=o["read"],
        in_stock=o["in_stock"],
        store=o["store"].removeprefix("www."),
        store_best_seller=o["best"],
        product_url=f"https://{o['store']}/products/{o['handle']}",
        image_url=o["image"],
        barcode=o["code"].zfill(12),
        label_id=label["DSLD ID"],
        asin=asin,
        serving_size=count(label["Serving Size"]),
        ingredients=listed,
        other_ingredients=label["other"],
        suggested_use=clean(label["Suggested Use"]),
        precautions=" ".join(dict.fromkeys(statements.get("Precautions", []))),
        label_claims=allowed_claims(said),
        label_marks=sorted(marks),
        guide=guide_keys(names, guide),
        for_children=bool(CHILDREN.search(f"{label['Brand Name']} {label['Product Name']}")),
    )


def add(work: Path, codes: list[str]) -> list[str]:
    """Append products to the inventory by barcode, under the same rules. Returns what it could
    not add. Existing numbers never change."""
    inventory, guide = get_inventory(), load_guide()
    have = {digits(p.barcode) for p in inventory.products}
    wanted = {digits(c) for c in codes} - have
    found = [o for o in candidates(work) if o["code"] in wanted]
    offers = {o["code"]: o for o in sorted(found, key=lambda o: (o["in_stock"], -o["price"]))}
    labels = read_labels(work / "dsld.zip", set(offers)) if offers else {}
    new, problems = [], [f"{c}: {NO_LABEL}" for c in sorted(wanted - set(labels))]
    for code in (c for c in map(digits, codes) if c in labels):
        made = record(offers[code], labels[code], guide)
        if isinstance(made, str):
            problems.append(f"{code}: {made}")
        else:
            # Not the count: retired numbers leave gaps, and a number is never used twice.
            number = max(int(p.sku[4:]) for p in [*inventory.products, *new]) + 1
            new.append(made.model_copy(update={"sku": f"SUP-{number:04d}"}))
    save(inventory.model_copy(update={"products": [*inventory.products, *new]}))
    return problems


def save(inventory: Inventory) -> None:
    text = inventory.model_dump_json(indent=1, exclude_defaults=True) + "\n"
    (DATA_DIR / "supplements.json").write_text(text, "utf-8", newline="\n")


def build(work: Path, size: int, amazon: Path | None = None) -> Inventory:
    work.mkdir(parents=True, exist_ok=True)
    guide = load_guide()
    print(verify_guide(guide, work), "guide quotes found word for word on the NIH pages")
    with ThreadPoolExecutor(len(STORES)) as pool:
        list(pool.map(lambda s: read_store(s, work), STORES))
    archive = work / "dsld.zip"
    if not archive.exists():
        archive.write_bytes(fetch(LABELS_URL, 600))
    offers = candidates(work)
    labels, amazon_ids = read_labels(archive, {o["code"] for o in offers}), asins(amazon)
    found, seen, left_out = [], set(), Counter[str]()
    for o in sorted(offers, key=lambda o: (not o["best"], not o["in_stock"])):
        label = labels.get(o["code"])
        made = record(o, label, guide, amazon_ids.get(o["code"])) if label else NO_LABEL
        if isinstance(made, Supplement):
            key = (made.brand.lower(), made.name.lower())
            if key not in seen:
                seen.add(key)
                found.append(made)
                continue
            made = REPEAT
        left_out[made] += 1
    picked = choose(found, size)
    products = [p.model_copy(update={"sku": f"SUP-{i:04d}"}) for i, p in enumerate(picked, 1)]
    print(f"{len(offers)} offers, {len(found)} joined to a label, {len(products)} chosen")
    print("left out:", dict(left_out))
    return Inventory(
        built=date.today().isoformat(),
        note=(
            "Names, ingredients, directions and warnings: NIH Dietary Supplement Label Database "
            "(CC0). Prices, stock and photo links: each store's public page on price_date. Not a "
            "sales ranking, and not covered by the HealthSpring OTC benefit."
        ),
        products=products,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--size", type=int, default=1000)
    parser.add_argument("--amazon", type=Path)
    args = parser.parse_args()
    inventory = build(args.work, args.size, args.amazon)
    save(inventory)
    print(f"{len(inventory.products)} products written")


if __name__ == "__main__":
    main()
