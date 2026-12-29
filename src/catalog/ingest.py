"""Build the catalog JSON and product thumbnails from the HealthSpring OTC booklet PDF.

    pip install -e ".[ingest]"
    python -m src.catalog.ingest path/to/otc-booklet.pdf

Rows are rebuilt from word coordinates. Plain text extraction of this PDF returns item
numbers, names and prices in separate, shifted columns, which pairs products with the
wrong prices. Anything unexpected raises ``IngestError`` instead of being guessed.
"""

from __future__ import annotations

import argparse
import hashlib
import re
from pathlib import Path
from typing import Any

from src.catalog.facts import HEALTHSPRING_FACTS
from src.catalog.models import CatalogData, Fact, Product
from src.catalog.store import DEFAULT_CATALOG_PATH

PRODUCT_PAGES = range(11, 60)  # 1-based, inclusive of page 59
MATERIAL_ID = "Y0036_26_1659429004_C"
_HEADING_SIZE = 16
_BODY_TOP, _BODY_BOTTOM = 73, 755  # between the table header bar and the page footer
_NAME_X, _STRENGTH_X, _PACKAGING_X, _PRICE_X = 161, 362, 448, 519


class IngestError(ValueError):
    pass


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def parse_row(item_number: str, words: list[dict[str, Any]], category: str, page: int) -> Product:
    """Turn the words of one table row into a Product."""
    columns: dict[str, list[str]] = {"name": [], "strength": [], "packaging": [], "price": []}
    # Strengths are centred, so a long one starts left of its column. Follow it leftwards
    # word by word; the gap between the name and the strength is wider than a space.
    strength = [w for w in words if _STRENGTH_X <= w["x0"] < _PACKAGING_X]
    for w in sorted(words, key=lambda w: -w["x0"]):
        if _NAME_X < w["x0"] < _STRENGTH_X and any(
            abs(w["top"] - s["top"]) < 1 and 0 <= s["x0"] - w["x1"] < 4.5 for s in strength
        ):
            strength.append(w)
    for w in sorted(words, key=lambda w: (round(w["top"]), w["x0"])):
        if w["x0"] >= _PRICE_X:
            columns["price"].append(w["text"])
        elif w["x0"] >= _PACKAGING_X:
            columns["packaging"].append(w["text"])
        elif w in strength:
            columns["strength"].append(w["text"])
        elif w["x0"] >= _NAME_X:
            columns["name"].append(w["text"])

    raw_name = _clean(" ".join(columns["name"]))
    price = "".join(columns["price"])
    if not re.fullmatch(r"\$\d+\.\d{2}", price):
        raise IngestError(f"page {page}, item {item_number}: unexpected price {price!r}")
    name = _clean(raw_name.replace("*", "").replace("‡", ""))
    packaging = _clean(" ".join(columns["packaging"]))
    if not name or not packaging:
        raise IngestError(f"page {page}, item {item_number}: missing name or packaging")
    return Product(
        item_number=item_number,
        category=category,
        name=name,
        strength=_clean(" ".join(columns["strength"])),
        packaging=packaging,
        price_cents=int(price[1:].replace(".", "")),
        part_b_d="*" in raw_name,
        dual_purpose="‡" in raw_name,
        page=page,
    )


def parse_page(
    words: list[dict[str, Any]], rules: list[float], page: int, category: str
) -> tuple[list[tuple[Product, float, float]], str]:
    """Parse one page. ``rules`` are the y positions of the lines under each row.

    Returns (product, row_top, row_bottom) tuples and the category in force at the end.
    """
    body = [w for w in words if _BODY_TOP < w["top"] < _BODY_BOTTOM]
    headings: dict[int, list[dict[str, Any]]] = {}
    for w in body:
        if round(w["size"]) == _HEADING_SIZE:
            headings.setdefault(round(w["top"]), []).append(w)
    marks = [
        (top, _clean(" ".join(w["text"] for w in sorted(ws, key=lambda w: w["x0"]))))
        for top, ws in sorted(headings.items())
    ]
    cells = [w for w in body if round(w["size"]) == 11 and w["top"] > 80]
    items = sorted(
        (w for w in cells if w["x0"] < 88 and re.fullmatch(r"\d{4}", w["text"])),
        key=lambda w: w["top"],
    )
    prices = [w for w in cells if w["text"].startswith("$")]
    if len(items) != len(prices):
        raise IngestError(f"page {page}: {len(items)} item numbers but {len(prices)} prices")

    rows = []
    for it in items:
        bottom = min((y for y in rules if y > it["top"]), default=None)
        if bottom is None:
            raise IngestError(f"page {page}, item {it['text']}: no line below the row")
        previous = max((y for y in rules if y < it["top"]), default=0.0)
        heading = max((t + 30 for t, _ in marks if t < it["top"]), default=0.0)
        top = max(previous, heading, _BODY_TOP)
        for mark_top, title in marks:
            if mark_top < it["top"]:
                category = title
        inside = [w for w in cells if top <= (w["top"] + w["bottom"]) / 2 < bottom and w is not it]
        rows.append((parse_row(it["text"], inside, category, page), top, bottom))
    return rows, category


def _words_only(text: str) -> str:
    """Rejoin words hyphenated across lines, then drop list bullets and spaced dashes."""
    text = re.sub(r"(\w)-\s+(\w)", r"\1-\2", text)
    return _clean(re.sub(r"[•\-]\s", " ", text))


def _page_text(page: Any) -> str:
    """Whole-page text plus each half on its own, so two-column pages read in order."""
    middle = page.width * 0.58
    parts = (
        page,
        page.crop((0, 0, middle, page.height)),
        page.crop((middle, 0, page.width, page.height)),
    )
    return "\n".join(part.extract_text() or "" for part in parts)


def verify_facts(page_text: dict[int, str]) -> list[Fact]:
    facts = []
    for ref_id, (topic, page, quote) in HEALTHSPRING_FACTS.items():
        if _words_only(quote) not in _words_only(page_text[page]):
            raise IngestError(f"{ref_id}: quote not found on page {page}")
        facts.append(Fact(ref_id=ref_id, topic=topic, page=page, quote=quote))
    return facts


def ingest(pdf_path: Path, out_path: Path, image_dir: Path | None = None) -> CatalogData:
    try:
        import pdfplumber
    except ImportError as e:
        raise SystemExit('Ingestion needs pdfplumber: pip install -e ".[ingest]"') from e

    with pdfplumber.open(pdf_path) as pdf:
        cover = _clean(pdf.pages[0].extract_text() or "")
        if MATERIAL_ID not in cover or "HealthSpring" not in cover:
            raise IngestError(
                f"{pdf_path.name} is not the HealthSpring 2026 OTC booklet "
                f"(material ID {MATERIAL_ID} is not on the cover)"
            )
        fact_pages = {page for _, page, _ in HEALTHSPRING_FACTS.values()}
        facts = verify_facts({n: _page_text(pdf.pages[n - 1]) for n in fact_pages})

        products: list[Product] = []
        category = ""
        if image_dir is not None:
            image_dir.mkdir(parents=True, exist_ok=True)
        for number in PRODUCT_PAGES:
            page = pdf.pages[number - 1]
            words = page.extract_words(extra_attrs=["size"])
            rules = sorted({round(ln["top"], 1) for ln in page.lines if ln["x0"] < 60})
            rows, category = parse_page(words, rules, number, category)
            products += [product for product, _, _ in rows]
            if image_dir is not None:
                shot = page.to_image(resolution=200).original.convert("RGB")
                scale = 200 / 72
                for product, top, bottom in rows:
                    box = tuple(int(v * scale) for v in (92, top + 2, 158, bottom - 2))
                    shot.crop(box).save(image_dir / f"{product.item_number}.jpg", quality=80)
            page.close()

    numbers = [p.item_number for p in products]
    if len(set(numbers)) != len(numbers):
        dupes = sorted({n for n in numbers if numbers.count(n) > 1})
        raise IngestError(f"duplicate item numbers: {dupes}")

    data = CatalogData(
        brand="HealthSpring",
        program="2026 Over-the-Counter (OTC) Benefit",
        plan_year=2026,
        source_doc=pdf_path.name,
        source_sha256=hashlib.sha256(pdf_path.read_bytes()).hexdigest(),
        source_material_id=MATERIAL_ID,
        phone="1-866-851-1579",
        tty="711",
        hours="Monday - Friday, 8 a.m. - 11 p.m. ET",
        website="HealthSpringFlex.com",
        mail_address="OTC Servicing Center, PO Box 526266, Miami, FL 33152-9819",
        facts=facts,
        products=products,
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(data.model_dump_json(indent=1) + "\n", encoding="utf-8")
    return data


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--out", type=Path, default=DEFAULT_CATALOG_PATH)
    parser.add_argument("--no-images", action="store_true")
    args = parser.parse_args()
    images = None if args.no_images else args.out.parent / "images"
    data = ingest(args.pdf, args.out, images)
    print(f"{len(data.products)} products and {len(data.facts)} facts written to {args.out}")


if __name__ == "__main__":
    main()
