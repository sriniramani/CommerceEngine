"""Score the supplement finder: retrieval, citations, warnings, refusals and prices.

python -m evals.supplements.run            # as configured
python -m evals.supplements.run --words    # without embeddings or a model
"""

from __future__ import annotations

import os
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import yaml

from src.supplements import finder
from src.supplements.models import get_guide, get_inventory

QUESTIONS = Path(__file__).with_name("questions.yaml")


def score(case: dict[str, Any]) -> tuple[list[str], finder.Finding, float]:
    """Problems found in one answer. An empty list is a pass."""
    start = time.perf_counter()
    f = finder.find(case["q"], case.get("me", ""))
    took, bad = time.perf_counter() - start, []
    guide, inventory = get_guide(), get_inventory()
    if (want := case.get("status")) and f.status != want:
        bad.append(f"status {f.status}, wanted {want}")
    if (want := case.get("purpose")) and guide.purposes[want].name not in {
        s.purpose for s in f.sources
    }:
        bad.append(f"purpose {want} not found, got {f.purposes}")
    if (want := case.get("held")) and not any(h.name.startswith(want) for h in f.held):
        bad.append(f"{want} was not held back")
    products = [p for o in f.offers if (p := inventory.get(o.sku))]
    if (want := case.get("not_offered")) and any(want in p.guide for p in products):
        bad.append(f"{want} was offered")
    if (want := case.get("under")) and any(p.price_cents > want * 100 for p in products):
        bad.append(f"an offer costs more than ${want}")
    # These hold for every answer, whatever the question.
    quotes = {u.quote for e in guide.ingredients.values() for u in e.uses}
    if any(s.quote not in quotes for s in f.sources):
        bad.append("a quote is not in the NIH guide")
    if len(products) != len(f.offers) or any(
        p.price != o.price for p, o in zip(products, f.offers)
    ):  # noqa: B905, E501
        bad.append("an offer differs from the inventory")
    if f.status in ("refer", "emergency", "blocked", "none") and f.offers:
        bad.append("products were offered with a refusal")
    return bad, f, took


def main() -> int:
    if "--words" in sys.argv:
        os.environ.pop(finder.KEY, None)
    cases = yaml.safe_load(QUESTIONS.read_text(encoding="utf-8"))
    failed, times, writers = 0, [], defaultdict(int)
    for half, rows in cases.items():
        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(score, rows))
        good = sum(not bad for bad, _, _ in results)
        failed += len(rows) - good
        print(f"{half}: {good} of {len(rows)} passed")
        for case, (bad, f, took) in zip(rows, results, strict=True):
            times.append(took)
            if f.sources:
                writers[f.written_by] += 1
            if bad:
                print(f"  {case['q']!r} {case.get('me', '')!r}: {'; '.join(bad)}")
    times.sort()
    p95 = times[int(len(times) * 0.95)]
    print(f"answers written by: {dict(writers)}")
    print(f"seconds: median {times[len(times) // 2]:.2f}, 95% under {p95:.2f}")
    return 1 if failed else 0


if __name__ == "__main__":
    from dotenv import load_dotenv

    load_dotenv()
    raise SystemExit(main())
