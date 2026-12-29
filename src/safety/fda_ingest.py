"""Turn the FDA OTC active ingredient PDF into data/safety/fda_ingredients.json.

    pip install -e ".[ingest]"
    python -m src.safety.fda_ingest path/to/OTC-Active-Ingredient-Alphabetical-Listing.pdf

Some codes in the PDF were damaged by a spreadsheet fill-down (benzocaine appears with 13 different
codes). A UNII ends in a check character, so damaged codes are detected and left out.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from src.safety.registry import FDA_PATH, valid_unii


def extract(pdf_path: Path) -> list[dict]:
    import pdfplumber

    found: dict[str, dict] = {}
    with pdfplumber.open(pdf_path) as pdf:
        for number, page in enumerate(pdf.pages, 1):
            if number == 1 and "OTC Active Ingredients" not in (page.extract_text() or ""):
                raise ValueError("This is not the FDA OTC active ingredient list")
            for table in page.extract_tables():
                for row in table:
                    cells = [(c or "").replace("\n", " ").strip() for c in row]
                    if len(cells) != 8 or not cells[1] or cells[1] == "Active Ingredient":
                        continue
                    unii, name, monograph = cells[0], cells[1].lower(), cells[2]
                    entry = found.setdefault(
                        name, {"name": name, "unii": [], "bad_unii": [], "uses": [], "page": number}
                    )
                    if unii:
                        codes = entry["unii" if valid_unii(unii) else "bad_unii"]
                        if unii not in codes:
                            codes.append(unii)
                    if monograph and monograph not in entry["uses"]:
                        entry["uses"].append(monograph)
    return sorted(found.values(), key=lambda e: e["name"])


def main() -> None:
    entries = extract(Path(sys.argv[1]))
    if len(entries) < 900:
        raise SystemExit(f"Only {len(entries)} ingredients found; expected more than 900")
    lines = ",\n".join(json.dumps(e, ensure_ascii=False) for e in entries)
    FDA_PATH.write_text(f"[\n{lines}\n]\n", encoding="utf-8")
    damaged = sum(bool(e["bad_unii"]) for e in entries)
    print(f"{len(entries)} ingredients, {damaged} with damaged codes left out")


if __name__ == "__main__":
    main()
