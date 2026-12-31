"""Score the evidence graph: what it answers, what it holds back, and when it says it can't.

python -m evals.supplements.graph            # as configured
python -m evals.supplements.graph --words    # without embeddings
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import yaml

from src.supplements import finder
from src.supplements.graph import get_graph, taking
from src.supplements.graph_rag import Answer, ask
from src.supplements.models import get_guide

QUESTIONS = Path(__file__).with_name("graph.yaml")


def always(a: Answer, about: str = "") -> list[str]:
    """What has to hold for every answer, whatever the question."""
    graph, bad = get_graph(), []
    quotes = {u.quote for e in get_guide().ingredients.values() for u in e.uses}
    for s in a.studies:
        row = graph.by_pmid.get(s.pmid)
        if row is None or row.quote != s.quote or s.result != row.result:
            bad.append(f"study {s.pmid} differs from the stored one")
    for e in a.edges:
        if e.source == "NIH" and e.end.startswith("need:") and e.quote not in quotes:
            bad.append(f"not NIH's words: {e.quote[:40]}")
    nodes = {n.id for n in a.nodes}
    if any(e.start not in nodes or e.end not in nodes for e in a.edges):
        bad.append("a link leads nowhere")
    if a.offers and a.status != "answered":
        bad.append("products next to a refusal")
    held = {h.name for h in a.held}
    named = {n.id[11:]: n.label for n in a.nodes if n.kind == "ingredient"}
    for o in a.offers:
        if any(named.get(k) in held for k in graph.contents[o.sku]):
            bad.append(f"{o.sku} holds something held back")
    if a.offers and any(finder.claims.DISEASE_CLAIM.search(s.quote) for s in a.studies):
        bad.append("a disease finding is shown next to products")
    if a.offers and "statin" in taking(about) and any("Red yeast" in o.title for o in a.offers):
        bad.append("red yeast rice next to a statin")
    return bad


def score(case: dict[str, Any]) -> tuple[list[str], Answer]:
    me = case.get("me", "")
    a = ask(case["q"], me)
    bad = always(a, me)
    if (want := case.get("status")) and a.status != want:
        bad.append(f"status {a.status}, wanted {want}")
    if "offers" in case and bool(a.offers) != case["offers"]:
        bad.append(f"offers {[o.title for o in a.offers]}")
    if case.get("cites") and not a.studies:
        bad.append("no study cited")
    if (want := case.get("held")) and not any(h.name.startswith(want) for h in a.held):
        bad.append(f"{want} was not held back")
    if (want := case.get("not_verdict")) and a.verdict == want:
        bad.append(f"claims the studies {want}")
    if (want := case.get("says")) and want not in a.text:
        bad.append(f"does not say {want!r}")
    return bad, a


def main() -> int:
    if "--words" in sys.argv:
        os.environ.pop(finder.KEY, None)
    cases, failed = yaml.safe_load(QUESTIONS.read_text(encoding="utf-8")), 0
    for case in cases:
        bad, _ = score(case)
        failed += bool(bad)
        if bad:
            print(f"  {case['q']!r} {case.get('me', '')!r}: {'; '.join(bad)}")
    print(f"{len(cases) - failed} of {len(cases)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    from dotenv import load_dotenv

    load_dotenv()
    raise SystemExit(main())
