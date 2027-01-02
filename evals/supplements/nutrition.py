"""Score the nutrition textbook answers, and check every quote against the stored book text.

python -m evals.supplements.nutrition            # as configured
python -m evals.supplements.nutrition --words    # without embeddings
"""

from __future__ import annotations

import sys
from contextlib import nullcontext
from pathlib import Path
from typing import Any

import yaml

from src.supplements import finder
from src.supplements.nutrition import get_nutrition
from src.supplements.nutrition_rag import BookAnswer, ask

QUESTIONS = Path(__file__).with_name("nutrition.yaml")


def faults(a: BookAnswer) -> list[str]:
    """What is wrong with any answer, whatever was asked."""
    book, bad = get_nutrition(), []
    for q in a.quotes:
        rows = book.rows("SELECT text FROM passage WHERE page BETWEEN ? AND ?", q.page - 2, q.page)
        if q.text not in " ".join(r["text"] for r in rows):
            bad.append(f"quote not on page {q.page}")
    if a.offers and any(e.warns for e in a.edges):
        bad.append("a product next to what a shortage or excess can cause")
    if a.status != "answered" and (a.offers or a.quotes):
        bad.append("an answer it should not have given")
    return bad


def score(a: BookAnswer, want: dict[str, Any]) -> list[str]:
    bad = faults(a)
    for name in ("status", "intent"):
        if name in want and getattr(a, name) != want[name]:
            bad.append(f"{name} {getattr(a, name)}")
    if "status" not in want and a.status != "answered":
        bad.append(f"status {a.status}")
    low = a.text.lower()
    if "says" in want and want["says"].lower() not in low:
        bad.append(f"does not say {want['says']}")
    if "not_says" in want and want["not_says"].lower() in low:
        bad.append(f"says {want['not_says']}")
    if "page" in want and want["page"] not in [q.page for q in a.quotes]:
        bad.append(f"does not cite page {want['page']}")
    if "offers" in want and bool(a.offers) != want["offers"]:
        bad.append(f"{len(a.offers)} products")
    foods = [f.food for f in a.foods]
    if "food" in want and want["food"] not in foods:
        bad.append(f"does not list {want['food']}")
    if "not_food" in want and want["not_food"] in foods:
        bad.append(f"lists {want['not_food']}")
    return bad


def run(words: bool = False) -> tuple[int, list[str]]:
    rows = yaml.safe_load(QUESTIONS.read_text(encoding="utf-8"))
    failed = []
    with finder.words_only() if words else nullcontext():
        for row in rows:
            if bad := score(ask(row["q"], row.get("me", "")), row):
                failed.append(f"{row['q']}: {'; '.join(bad)}")
    return len(rows), failed


def main() -> None:
    from dotenv import load_dotenv

    load_dotenv()
    total, failed = run("--words" in sys.argv)
    print("\n".join(failed))
    print(f"{total - len(failed)} of {total} right")
    raise SystemExit(bool(failed))


if __name__ == "__main__":
    main()
