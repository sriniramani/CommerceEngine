"""Build `nutrition.sqlite` from the textbook and `nutrition.yaml`. Run by hand; the app never does.

    python -m src.supplements.nutrition_build book --pdf BOOK.pdf
    python -m src.supplements.nutrition_build vectors             # needs SUPPLEMENT_OPENAI_API_KEY
    python -m src.supplements.nutrition_build products --work FOLDER

`book` needs pdftotext. It stops if any quote is not word for word on its printed page, or if a
name is unknown. `vectors` embeds the passages, for search by meaning. `products` adds the barcodes
listed in nutrition.yaml to the inventory, under the same rules as every other one (see build.py).
"""

from __future__ import annotations

import argparse
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

import numpy as np
import yaml

from src.supplements import build
from src.supplements.graph import names
from src.supplements.nutrition import DATABASE, SAYS, SOURCE_FILE
from src.supplements.nutrition_text import Passage, passages, read_pdf

AGES = ((19, 30), (31, 50), (51, 70), (71, 120))
# The book's older tables use IU. 1 IU of vitamin A from animal foods is 0.3 mcg, of D 0.025 mcg.
IU = {"vitamin_a": 0.3, "vitamin_d": 0.025}
MINERALS = set(
    "calcium chromium copper iodine iron magnesium manganese molybdenum phosphorus potassium "
    "selenium zinc".split()
)
SCHEMA = """
CREATE TABLE about (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE node (key TEXT, kind TEXT, name TEXT NOT NULL, words TEXT NOT NULL DEFAULT '',
  needs TEXT NOT NULL DEFAULT '', page INTEGER NOT NULL DEFAULT 0, quote TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (kind, key));
CREATE TABLE fact (of_ TEXT NOT NULL, kind TEXT NOT NULL, to_ TEXT NOT NULL, page INTEGER NOT NULL,
  quote TEXT NOT NULL);
CREATE INDEX fact_of ON fact (of_);
CREATE INDEX fact_to ON fact (to_);
CREATE TABLE food (of_ TEXT NOT NULL, name TEXT NOT NULL, serving TEXT NOT NULL,
  amount REAL NOT NULL, unit TEXT NOT NULL, kind TEXT NOT NULL, page INTEGER NOT NULL);
CREATE TABLE target (of_ TEXT NOT NULL, sex TEXT NOT NULL, from_age INTEGER NOT NULL,
  to_age INTEGER NOT NULL, amount REAL NOT NULL, unit TEXT NOT NULL, basis TEXT NOT NULL,
  source TEXT NOT NULL, url TEXT NOT NULL);
CREATE TABLE seen (of_ TEXT PRIMARY KEY, name TEXT NOT NULL, url TEXT NOT NULL,
  price TEXT NOT NULL);
CREATE TABLE passage (id INTEGER PRIMARY KEY, page INTEGER NOT NULL, section TEXT NOT NULL,
  text TEXT NOT NULL);
CREATE VIRTUAL TABLE passage_words USING fts5 (text, section, content='passage',
  content_rowid='id', tokenize='porter');
CREATE TABLE vector (passage INTEGER PRIMARY KEY, data BLOB NOT NULL);
"""


def load() -> dict[str, Any]:
    return yaml.safe_load(SOURCE_FILE.read_text(encoding="utf-8"))


def _pattern(name: str, match: list[str]) -> str:
    return "|".join(rf"(?<![a-z0-9]){re.escape(w.lower())}s?(?![a-z0-9])" for w in [name, *match])


def problems(data: dict[str, Any], found: list[Passage]) -> list[str]:
    """Everything wrong with nutrition.yaml, in words."""
    near: dict[int, str] = {}
    for p in found:  # a passage may run over to the next page
        for page in range(p.page, p.page + 3):
            near[page] = f"{near.get(page, '')} {p.text}"
    known = {*names(), *data["also"]}
    wrong = [f"{g}: no such nutrient {n}" for g, v in data["goals"].items() for n in v["needs"]
             if n not in known]  # fmt: skip
    quotes = [(g, v["page"], v["quote"]) for g, v in data["goals"].items()]
    for key, rows in data["facts"].items():
        if key not in known:
            wrong.append(f"{key}: not an ingredient we know")
        for kind, to, page, quote in rows:
            quotes.append((key, page, quote))
            good = {"short": data["groups"], "helps": known, "blocks": known, "note": {""}}
            if kind not in {*SAYS, "note"} or (kind in good and to not in good[kind]):
                wrong.append(f"{key}: {kind} {to!r} is not valid")
    wrong += [f"{k}: not on page {n}: {q!r}" for k, n, q in quotes if q not in near.get(n, "")]
    wrong += [f"{k}: has amounts but no facts" for k in [*data["foods"], *data["targets"]["rows"]]
              if k not in data["facts"]]  # fmt: skip
    return wrong


def _kept(path: Path, found: list[Passage]) -> list[tuple[int, bytes]]:
    """The vectors already stored, if they were made from these same passages."""
    if not path.exists():
        return []
    with closing(sqlite3.connect(path)) as db:
        old = db.execute("SELECT page, section, text FROM passage ORDER BY id").fetchall()
        rows = db.execute("SELECT passage, data FROM vector").fetchall()
    return rows if old == [tuple(p) for p in found] else []


def write(data: dict[str, Any], found: list[Passage], out: Path = DATABASE) -> None:
    """Make the database. The old file is replaced only when this succeeds."""
    vectors = _kept(out, found)
    draft = out.with_suffix(".building")
    draft.unlink(missing_ok=True)
    also, more, called = data["also"], names(), data["also_called"]
    with closing(sqlite3.connect(draft)) as db, db:
        db.executescript(SCHEMA)
        about = {**data["source"], "targets": data["targets"]["source"],
                 "seen_on": data["seen"]["read_on"]}  # fmt: skip
        db.executemany("INSERT INTO about VALUES (?, ?)", about.items())
        node = (
            "INSERT INTO node (kind, key, name, words, needs, page, quote) VALUES (?,?,?,?,?,?,?)"
        )
        for key in data["facts"]:
            name, match = (also[key]["name"], also[key]["match"]) if key in also else more[key]
            match, name = [*match, name], data["shown_as"].get(key, name)
            db.execute(node, ("nutrient", key, name, _pattern(name, match + called.get(key, [])),
                              "", 0, ""))  # fmt: skip
        for key, g in data["groups"].items():
            db.execute(node, ("group", key, g["name"], g["words"], "", 0, ""))
        for key, g in data["goals"].items():
            needs = " ".join(g["needs"])
            db.execute(node, ("goal", key, g["name"], "", needs, g["page"], g["quote"]))
        points: dict[str, None] = {}
        for key, rows in data["facts"].items():
            for kind, to, page, quote in rows:
                db.execute("INSERT INTO fact VALUES (?,?,?,?,?)", (key, kind, to, page, quote))
                if kind in ("does", "lack", "excess"):
                    points[to] = None
        for name in points:
            words = data["words"].get(name) or re.escape(name.lower())
            db.execute(node, ("point", name, name, words, "", 0, ""))
        for key, table in data["foods"].items():
            unit = table["unit"]
            scale = IU[key] if unit == "IU" else 1
            for row in table["rows"]:
                name, serving, amount, kind = (x.strip() for x in row.split("|"))
                value = round(float(amount) * scale, 2)
                db.execute("INSERT INTO food VALUES (?,?,?,?,?,?,?)",
                           (key, name, serving, value, "mcg" if unit == "IU" else unit, kind,
                            table["page"]))  # fmt: skip
        targets = data["targets"]
        rows = [(k, r, r["basis"], targets["source"],
                 targets["minerals" if k in MINERALS else "vitamins"])
                for k, r in targets["rows"].items()]  # fmt: skip
        rows += [(k, r, "", f"the book, page {r['page']}", data["source"]["url"])
                 for k, r in targets["book"].items()]  # fmt: skip
        target = "INSERT INTO target VALUES (?,?,?,?,?,?,?,?,?)"
        for key, r, basis, source, url in rows:
            about_it = (r["unit"], basis, source, url)
            for sex, column in (("man", "men"), ("woman", "women")):
                for (low, high), amount in zip(AGES, r[column], strict=True):
                    db.execute(target, (key, sex, low, high, amount, *about_it))
        for key, s in data["seen"]["rows"].items():
            db.execute("INSERT INTO seen VALUES (?,?,?,?)", (key, s["name"], s["url"], s["price"]))
        db.executemany("INSERT INTO passage VALUES (?,?,?,?)",
                       [(n, *p) for n, p in enumerate(found, 1)])  # fmt: skip
        db.executemany("INSERT INTO vector VALUES (?, ?)", vectors)
        db.execute("INSERT INTO passage_words (passage_words) VALUES ('rebuild')")
    draft.replace(out)


def save_vectors(path: Path = DATABASE) -> int:
    from src.supplements.finder import embed

    with closing(sqlite3.connect(path)) as db, db:
        rows = db.execute("SELECT id, section, text FROM passage ORDER BY id").fetchall()
        matrix = embed([f"{section}. {text}" for _, section, text in rows]).astype(np.float16)
        db.execute("DELETE FROM vector")
        stored = [(r[0], v.tobytes()) for r, v in zip(rows, matrix, strict=True)]
        db.executemany("INSERT INTO vector VALUES (?, ?)", stored)
    return len(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("step", choices=["book", "vectors", "products"])
    parser.add_argument("--pdf", type=Path)
    parser.add_argument("--work", type=Path)
    args = parser.parse_args()
    data = load()
    if args.step == "book":
        found = passages(read_pdf(args.pdf))
        if wrong := problems(data, found):
            raise SystemExit("\n".join(wrong))
        write(data, found)
        quotes = sum(map(len, data["facts"].values())) + len(data["goals"])
        print(f"{quotes} quotes found on their pages, {len(found)} passages written")
    elif args.step == "products":
        left = build.add(args.work, list(data["products"]))
        print("\n".join(left) or "all there")
    else:
        from dotenv import load_dotenv

        load_dotenv()
        if not os.environ.get("SUPPLEMENT_OPENAI_API_KEY"):
            raise SystemExit("Set SUPPLEMENT_OPENAI_API_KEY first.")
        print(save_vectors(), "passages embedded")


if __name__ == "__main__":
    main()
