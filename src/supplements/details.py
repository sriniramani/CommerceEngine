"""Fill gaps in the inventory from each product's own store page.

    pip install -e ".[updates]"
    python -m src.supplements.details --work FOLDER [--pages export.jsonl]

NIH's label record stays the first source. A store page only fills what the record leaves out, and
only when the page is for that very item. It also adds what NIH does not hold: the star rating, the
number of reviews, and any California warning. Text is copied as the store wrote it. No model reads
it, and nothing is guessed: a fact that neither source prints is listed in ``not_stated``.

``--pages`` takes a Firecrawl batch export, whose text shows sections that a script opens. With
FIRECRAWL_API_KEY set, pages come through Firecrawl. Otherwise public pages are read directly, one
at a time for each store. Pages that a store's robots.txt closes to us are not read, and a store
that refuses is left alone. Results are kept in FOLDER, so a stopped run carries on.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import time
import urllib.parse
import urllib.robotparser
from collections import Counter, defaultdict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

from pydantic import BaseModel

from src.supplements.build import AGENT, SECONDS_BETWEEN_CALLS, clean, digits, fetch
from src.supplements.models import DATA_DIR, Inventory, Supplement, get_inventory
from src.supplements.updates import plain

GAPS = ("form", "other_ingredients", "suggested_use", "precautions")
_CALIFORNIA = re.compile(
    r"((?:Specific )?Warning for\b[^.⚠]{0,300}[.:]\s*)?[⚠️\s]*"  # some name the flavors they cover
    r"(WARNING:? (?:(?:Consuming )?this product can expose you\b.{0,300}?"
    r"(?:reproductive harm|cancer)\b(?! and| or|,)|(?:Reproductive Harm|Cancer) . www\S+gov))",
    re.I,
)
_LINKED = re.compile(r'href="[^"]*p65-(reproductive-harm|cancer)[^"]*"', re.I)
# The words on a label's own count, such as "90 Caplets", say what form it is.
_FORMS = {
    "Caplet": r"caplets?", "Soft Chew": r"soft chews?", "Chewable": r"chewables?",
    "Packet": r"packets?", "Flakes": r"flakes", "Granules": r"granules",
}  # fmt: skip


class Page(BaseModel):
    """What one store page adds."""

    rating: float | None = None
    reviews: int = 0
    warning: str = ""


def _score(value: str | None, number: str | None) -> tuple[int, float] | None:
    if value is None or number is None:
        return None
    rating, reviews = float(value), int(number.replace(",", ""))
    return (reviews, round(rating, 1)) if 0 < rating <= 5 and reviews > 0 else None


def read_page(source: str) -> Page:
    """The rating, review count and California warning in a store page's HTML."""
    found = []
    for block in re.findall(r'"aggregateRating"\s*:\s*\{([^}]*)\}', source):
        value = re.search(r'"ratingValue"\s*:\s*"?([\d.]+)', block)
        number = re.search(r'"(?:reviewCount|ratingCount)"\s*:\s*"?(\d+)', block)
        found.append(_score(value and value[1], number and number[1]))
    badge = re.search(
        r"data-average-rating='([\d.]+)'\s+data-number-of-reviews='(\d+)'", source.replace('"', "'")
    )
    found.append(_score(badge and badge[1], badge and badge[2]))
    text = clean(re.sub(r"<(script|style)\b.*?</\1>", " ", source, flags=re.S | re.I))
    shown = re.search(
        r"Customer Reviews (?:#* ?Customer Reviews )?(\d\.\d) ([\d,]+) reviews?\b", text
    )
    found.append(_score(shown and shown[1], shown and shown[2]))
    # Where a page gives two totals, one is out of date. The larger is the newer.
    reviews, rating = max((f for f in found if f), default=(0, None))
    warnings = [clean(" ".join(filter(None, m.groups()))) + "." for m in _CALIFORNIA.finditer(text)]
    if not warnings and (link := _LINKED.search(source)):
        harm = link[1].lower().replace("-", " ")
        warnings = [f"The store page links to a California warning for {harm}."]
    return Page(rating=rating, reviews=reviews, warning=" ".join(dict.fromkeys(warnings)))


def covers(page: str, product: Supplement) -> bool:
    """Whether the page is for this very item: its barcode is there, or its form is in the address.

    One store sells a powder and capsules from the capsules' page.
    """
    kind = (product.form or form_of(product)).lower().split(" ")[0]
    in_address = bool(kind) and kind in product.product_url.lower()
    return bool(page) and (digits(product.barcode) in page or in_address)


def read_sections(page: str, product: Supplement) -> dict[str, str]:
    """Label facts in a page's Markdown, word for word."""
    if not covers(page, product):
        return {}
    patterns = {
        "precautions": r"^#* ?Caution / Warning\s*\n(.+?)(?=\n\s*(?:SERVINGS PER|UPC\b))",
        "suggested_use": r"^#* ?Directions\s*\n(.+?)(?=\n\s*(?:#|!|Caution / Warning))",
        "other_ingredients": r"^\*{0,2}Other Ingredients:?\*{0,2}:?(.+?)$",
    }
    found = {}
    for field, pattern in patterns.items():
        if m := re.search(pattern, page, re.S | re.M | re.I):
            found[field] = plain(m[1])
    if m := re.search(r"^\*\*WARNING:\*\*(.+?)$", page, re.M):
        found.setdefault("precautions", plain(m[1]))
    # One store prints its ingredients under "Directions".
    if "take" not in (use := found.get("suggested_use", "")).lower() and "mix" not in use.lower():
        found.pop("suggested_use", None)
    return found


def form_of(product: Supplement) -> str:
    text = f"{product.size} {product.serving_size} {product.name}"
    return next((k for k, v in _FORMS.items() if re.search(rf"\b{v}\b", text, re.I)), "")


def fill(product: Supplement, page: Page | None, text: str, today: str) -> Supplement:
    """The product with its gaps filled. NIH's own words are never replaced."""
    change: dict[str, object] = {}
    filled, extra = dict(product.filled), read_sections(text, product)
    for field in GAPS:
        if getattr(product, field):
            continue
        if field == "form" and (value := form_of(product)):
            change[field], filled[field] = value, "words on the label"
        elif value := extra.get(field, ""):
            change[field], filled[field] = value, f"store page, {today}"
    if covers(text, product):
        after = product.model_copy(update=change)
        change["not_stated"] = [f for f in GAPS if not getattr(after, f)]
    if page:
        change |= {"rating": page.rating, "reviews": page.reviews, "store_warning": page.warning}
    return product.model_copy(update=change | {"filled": filled})


def reader() -> Callable[[str], str]:
    if not (key := os.environ.get("FIRECRAWL_API_KEY")):
        return lambda url: fetch(url).decode("utf-8", errors="replace")
    from firecrawl import Firecrawl

    app = Firecrawl(api_key=key)
    return lambda url: app.scrape(url, formats=["rawHtml"], proxy="basic").raw_html or ""


def allowed(site: str) -> Callable[[str], bool]:
    """The store's robots.txt. If it cannot be read, nothing is."""
    rules = urllib.robotparser.RobotFileParser()
    rules.parse(fetch(f"{site}/robots.txt").decode("utf-8", errors="replace").splitlines())
    return lambda url: rules.can_fetch(AGENT["User-Agent"], url)


def read_store(products: list[Supplement], read: Callable[[str], str], work: Path) -> str:
    """Save what each page of one store adds."""
    parts = urllib.parse.urlsplit(products[0].product_url)
    may_read = allowed(f"{parts.scheme}://{parts.netloc}")
    done = 0
    for p in products:
        path, url = work / f"{p.sku}.json", urllib.parse.quote(p.product_url, safe=":/?=&%")
        if path.exists() or not may_read(url):
            continue
        time.sleep(SECONDS_BETWEEN_CALLS)
        try:
            page = read_page(read(url))
        except Exception as e:  # noqa: BLE001 - the store or Firecrawl may fail in many ways
            if re.search(r"\b(?:401|402|403|429)\b|rate limit", str(e), re.I):
                return f"{p.store}: stopped after {done}, the site refused ({e})"
            continue
        path.write_text(page.model_dump_json(), encoding="utf-8")
        done += 1
    return f"{products[0].store}: {done} pages read"


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument(
        "--pages",
        type=Path,
        nargs="*",
        default=[],
        help="Firecrawl batch export with url and content",
    )
    args = parser.parse_args()
    args.work.mkdir(parents=True, exist_ok=True)
    inventory, stores = get_inventory(), defaultdict(list)
    for p in inventory.products:
        stores[p.store].append(p)
    with ThreadPoolExecutor(len(stores)) as pool:
        read = reader()
        for line in pool.map(lambda ps: read_store(ps, read, args.work), stores.values()):
            print(line)
    texts: dict[str, str] = {}
    for file in args.pages:
        for line in file.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            texts[row["url"]] = row["content"]
    products = []
    for p in inventory.products:
        path = args.work / f"{p.sku}.json"
        page = Page.model_validate_json(path.read_text(encoding="utf-8")) if path.exists() else None
        text = texts.get(p.product_url, "")
        if page and page.rating is None and text:  # a rating that a script puts on the page
            shown = read_page(text)
            page = page.model_copy(update={"rating": shown.rating, "reviews": shown.reviews})
        products.append(fill(p, page, text, date.today().isoformat()))
    out = Inventory(built=inventory.built, note=inventory.note, products=products)
    (DATA_DIR / "supplements.json").write_text(
        out.model_dump_json(indent=1, exclude_defaults=True) + "\n", encoding="utf-8"
    )
    print("filled:", dict(Counter(f for p in products for f in p.filled)))
    print("printed by neither source:", dict(Counter(f for p in products for f in p.not_stated)))
    print(sum(p.rating is not None for p in products), "ratings,",
          sum(bool(p.store_warning) for p in products), "California warnings")  # fmt: skip


if __name__ == "__main__":
    main()
