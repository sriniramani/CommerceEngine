"""A local, searchable copy of every label NIH lists as on the US market (about 122,000).

    python -m src.supplements.label_store --work FOLDER

The source is the NIH Dietary Supplement Label Database (public domain). "On the market" is what
NIH recorded. It is not a legal ruling: the FDA does not approve supplements before they are sold.
Labels that name an ingredient the FDA objects to are marked, and searches leave them out.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import time
import zipfile
from collections import defaultdict
from contextlib import closing
from pathlib import Path
from typing import Any

from src.supplements import build
from src.supplements.claims import allowed_claims
from src.supplements.models import DATA_DIR

STORE = DATA_DIR / "labels.sqlite"
MARKET_NOTE = (
    "NIH listed this label as on the US market. That is not a legal ruling. The FDA does not "
    "approve supplements before sale."
)
FDA_PAGE = (
    "https://www.fda.gov/food/dietary-supplements/"
    "information-select-dietary-supplement-ingredients-and-other-substances"
)
SCHEMA = """
CREATE TABLE label (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, brand TEXT NOT NULL, barcode TEXT NOT NULL,
  form TEXT NOT NULL, size TEXT NOT NULL, serving TEXT NOT NULL, ingredients TEXT NOT NULL,
  other_ingredients TEXT NOT NULL, directions TEXT NOT NULL, warnings TEXT NOT NULL,
  claims TEXT NOT NULL, marks TEXT NOT NULL, entered TEXT NOT NULL, fda_concerns TEXT NOT NULL);
CREATE INDEX label_barcode ON label (barcode);
CREATE VIRTUAL TABLE words USING fts5 (id UNINDEXED, name, brand, ingredients, tokenize='porter');
CREATE TABLE about (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


class StoreMissingError(RuntimeError):
    """The database file has not been built on this computer."""


def create(archive: Path, out: Path = STORE) -> int:
    """Build the store from the NIH download. The old file is replaced only when this succeeds."""
    labels: dict[str, dict[str, Any]] = {}
    with zipfile.ZipFile(archive) as z:
        for r in build.rows(z, "ProductOverview"):
            if r["Market Status"] == "On Market":
                labels[r["DSLD ID"]] = {**r, "facts": [], "statements": defaultdict(list)}
        for r in build.rows(z, "DietarySupplementFacts"):
            if (label := labels.get(r["DSLD ID"] or "")) and r["Ingredient"]:
                label["facts"].append(r)
        for r in build.rows(z, "LabelStatements"):
            if (label := labels.get(r["DSLD ID"] or "")) and r["Statement"]:
                label["statements"][r["Statement Type"]].append(build.clean(r["Statement"]))
        for r in build.rows(z, "OtherIngredients"):
            if label := labels.get(r["DSLD ID"] or ""):
                label["other"] = build.clean(r["Other Ingredients"] or "")
    draft = out.with_suffix(".building")
    draft.unlink(missing_ok=True)
    with closing(sqlite3.connect(draft)) as db, db:
        db.executescript(SCHEMA)
        for key, label in labels.items():
            facts = build.ingredients(label)
            statements: dict[str, list[str]] = label["statements"]
            said = [s for group in statements.values() for s in group]
            name, brand = build.clean(label["Product Name"]), build.clean(label["Brand Name"])
            names = " | ".join(i.name for i in facts)
            marks = {m.group().lower() for s in said for m in build.DIET.finditer(s)}
            db.execute(
                f"INSERT INTO label VALUES ({','.join('?' * 15)})",
                (
                    key,
                    name,
                    brand,
                    build.digits(label["Bar Code"]),
                    build.form(label["Supplement Form [LanguaL]"]),
                    build.count(label["Net Contents"]),
                    build.count(label["Serving Size"]),
                    json.dumps([i.model_dump(exclude_defaults=True) for i in facts]),
                    label.get("other", ""),
                    build.clean(label["Suggested Use"]),
                    " ".join(dict.fromkeys(statements.get("Precautions", []))),
                    json.dumps(allowed_claims(said)),
                    json.dumps(sorted(marks)),
                    label["Date Entered into DSLD"],
                    json.dumps(build.concerns(f"{name} | {names} | {label.get('other', '')}")),
                ),
            )
            db.execute("INSERT INTO words VALUES (?,?,?,?)", (key, name, brand, names))
        db.executemany(
            "INSERT INTO about VALUES (?,?)",
            [
                ("source", build.LABELS_URL),
                ("built", time.strftime("%Y-%m-%d")),
                ("newest_label", max(r["Date Entered into DSLD"] for r in labels.values())),
                ("labels", str(len(labels))),
            ],
        )
    os.replace(draft, out)
    return len(labels)


class LabelStore:
    """Read-only access. Every query uses bound values, and the file is opened read-only."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or Path(os.environ.get("SUPPLEMENT_LABELS_PATH") or STORE)
        if not self.path.exists():
            raise StoreMissingError(
                "The label store is not built yet. Run: "
                "python -m src.supplements.label_store --work FOLDER"
            )

    def _read(self, sql: str, values: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
        with closing(sqlite3.connect(f"{self.path.as_uri()}?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            return db.execute(sql, values).fetchall()

    def about(self) -> dict[str, str]:
        found = {r["key"]: r["value"] for r in self._read("SELECT * FROM about")}
        marked = self._read("SELECT count(*) AS n FROM label WHERE fda_concerns != '[]'")
        return {**found, "labels_with_an_fda_concern": str(marked[0]["n"]), "note": MARKET_NOTE}

    def search(
        self,
        query: str = "",
        ingredient: str = "",
        brand: str = "",
        limit: int = 10,
        include_fda_concerns: bool = False,
    ) -> list[dict[str, Any]]:
        """Labels that contain every word given, best match first."""
        parts = [_match(query), _match(ingredient, "ingredients"), _match(brand, "brand")]
        match = " AND ".join(p for p in parts if p)
        if not match:
            return []
        concern = "" if include_fda_concerns else "AND l.fda_concerns = '[]' "
        rows = self._read(
            "SELECT l.* FROM words w JOIN label l ON l.id = w.id WHERE words MATCH ? "
            f"{concern}ORDER BY bm25(words, 0, 5, 3, 1), l.entered DESC LIMIT ?",
            (match, max(1, min(limit, 50))),
        )
        return [_record(r) for r in rows]

    def get(self, label_id: str = "", barcode: str = "") -> list[dict[str, Any]]:
        """One label by its NIH number, or every label that carries a barcode, newest first."""
        if label_id:
            rows = self._read("SELECT * FROM label WHERE id = ?", (label_id.strip(),))
        elif len(code := build.digits(barcode)) >= 8:
            rows = self._read(
                "SELECT * FROM label WHERE barcode = ? ORDER BY entered DESC LIMIT 20", (code,)
            )
        else:
            rows = []
        return [_record(r) for r in rows]


def _match(text: str, column: str = "") -> str:
    """Words as quoted FTS terms, so nothing a caller types is read as query syntax."""
    words = re.findall(r"[A-Za-z0-9]+", text)[:12]
    return " AND ".join(f'{column + ":" if column else ""}"{w}"' for w in words)


def _record(row: sqlite3.Row) -> dict[str, Any]:
    found = dict(row)
    for key in ("ingredients", "claims", "marks", "fda_concerns"):
        found[key] = json.loads(found[key])
    found["barcode"] = found["barcode"].zfill(12) if found["barcode"] else ""
    found["label_url"] = f"https://dsld.od.nih.gov/label/{found['id']}"
    found["market_note"] = MARKET_NOTE
    if found["fda_concerns"]:
        found["fda_page"] = FDA_PAGE
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--work", type=Path, required=True, help="where the download is kept")
    args = parser.parse_args()
    archive = args.work / "dsld.zip"
    if not archive.exists():
        args.work.mkdir(parents=True, exist_ok=True)
        archive.write_bytes(build.fetch(build.LABELS_URL, 600))
    print(f"{create(archive):,} labels written to {STORE}")


if __name__ == "__main__":
    main()
