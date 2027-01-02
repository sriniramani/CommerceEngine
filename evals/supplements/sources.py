"""Score the quotes from official pages, and check each against the stored page.

python -m evals.supplements.sources            # as configured
python -m evals.supplements.sources --words    # without embeddings
"""

from __future__ import annotations

import sys
from contextlib import nullcontext
from pathlib import Path
from typing import Any

import yaml

from src.supplements import finder, sources

QUESTIONS = Path(__file__).with_name("sources.yaml")


def load() -> list[dict[str, Any]]:
    return yaml.safe_load(QUESTIONS.read_text(encoding="utf-8"))


def faults(case: dict[str, Any]) -> list[str]:
    found, bad = sources.search(case["q"]), []
    quotes = found["quotes"]
    for q in quotes:
        rows = sources.get_pages().rows("SELECT text FROM passage WHERE url = ?", q["url"])
        if not any(q["text"] in r["text"] for r in rows):
            bad.append("a quote that is not on its page")
    if "title" in case and case["title"] not in [q["title"] for q in quotes]:
        bad.append(f"does not quote {case['title']}, got {[q['title'] for q in quotes]}")
    if "says" in case and not any(case["says"].lower() in q["text"].lower() for q in quotes):
        bad.append(f"no quote says {case['says']!r}")
    if "status" in case and (found["status"] != case["status"] or quotes):
        bad.append(f"status {found['status']} with {len(quotes)} quotes")
    return bad


def main() -> None:
    from dotenv import load_dotenv

    load_dotenv()
    cases, right = load(), 0
    with finder.words_only() if "--words" in sys.argv else nullcontext():
        for case in cases:
            if bad := faults(case):
                print(f"{case['q']}\n  {'; '.join(bad)}")
            right += not bad
    print(f"{right} of {len(cases)} right")
    raise SystemExit(right < len(cases))


if __name__ == "__main__":
    main()
