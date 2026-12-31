"""Find published studies for a question: word search and meaning search, joined by rank.

The two rankings are fused with reciprocal rank fusion, as in the open project `supplements-rag`
(https://github.com/LOsioChico/supplements-rag, MIT). A study counts only if its own title names the
ingredient asked about, and its title or quote names the topic. Being close in meaning is not
enough: a study of one plant says nothing about another.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
from collections import Counter
from functools import lru_cache

import numpy as np

from src.supplements.finder import embed, meaning_search
from src.supplements.graph import Study, get_graph
from src.supplements.models import DATA_DIR

logger = logging.getLogger(__name__)
VECTORS = DATA_DIR / "study_vectors.npz"
FUSION, K1, B = 60, 1.5, 0.75  # the usual constants for fusion and for BM25
_KIND = {"meta-analysis": 0, "systematic review": 1, "randomized trial": 2}
_STOP = set(
    "the a an and or of for in on to is are does do did can with what which who how it that this "
    "there any effective effect effects help helps good study studies research evidence say about "
    "my me i you take taking supplement supplements work works".split()
)


def words(text: str) -> list[str]:
    found = re.findall(r"[a-z0-9]+", text.lower())
    return [re.sub(r"(?<=[a-z]{3})s$", "", w) for w in found if w not in _STOP]


class _Words:
    """BM25 over the title and quote of each study."""

    def __init__(self, texts: list[str]) -> None:
        self.docs = [Counter(words(t)) for t in texts]
        self.sizes = [sum(d.values()) for d in self.docs]
        self.mean = sum(self.sizes) / max(len(self.sizes), 1)
        seen = Counter(w for d in self.docs for w in d)
        n = len(self.docs)
        self.weight = {w: math.log(1 + (n - c + 0.5) / (c + 0.5)) for w, c in seen.items()}

    def score(self, query: list[str], i: int) -> float:
        doc, size = self.docs[i], self.sizes[i]
        return sum(
            self.weight[w] * doc[w] * (K1 + 1) / (doc[w] + K1 * (1 - B + B * size / self.mean))
            for w in query
            if w in doc
        )


def _text(s: Study) -> str:
    return f"{s.title} {s.quote}"


@lru_cache(maxsize=1)
def _words() -> _Words:
    return _Words([_text(s) for s in get_graph().studies.studies])


def fingerprint() -> str:
    joined = "\n".join(_text(s) for s in get_graph().studies.studies)
    return hashlib.sha256(joined.encode()).hexdigest()


def save_vectors() -> int:
    matrix = embed([_text(s) for s in get_graph().studies.studies]).astype(np.float16)
    np.savez_compressed(VECTORS, matrix=matrix, of=fingerprint())
    return len(matrix)


@lru_cache(maxsize=1)
def _vectors() -> np.ndarray | None:
    if not VECTORS.exists():
        return None
    with np.load(VECTORS) as f:
        if str(f["of"]) != fingerprint():
            logger.warning("The study vectors are out of date. Searching by words only.")
            return None
        return f["matrix"].astype(np.float32)


@lru_cache(maxsize=256)
def _embedded(question: str) -> np.ndarray:
    return embed([question])[0]


def _meaning(question: str, rows: list[int]) -> list[int] | None:
    """The rows, nearest in meaning first. None when embeddings can't be used."""
    stored = _vectors() if meaning_search() else None
    if stored is None:
        return None
    try:
        asked = _embedded(question)
    except Exception as e:  # the network or the key; the word search still works
        logger.warning("Embedding failed (%s). Searching by words only.", type(e).__name__)
        return None
    scores = stored[rows] @ asked
    return [rows[i] for i in np.argsort(-scores, kind="stable")]


def fuse(*rankings: list[int]) -> list[int]:
    """Reciprocal rank fusion: a row near the top of several lists beats a row atop one."""
    score: dict[int, float] = {}
    for ranking in rankings:
        for rank, row in enumerate(ranking):
            score[row] = score.get(row, 0.0) + 1 / (FUSION + rank)
    return sorted(score, key=lambda r: (-score[r], r))


# "Fiber" and "probiotics" cover many substances. A question about one is not about the others.
_FAMILIES = {
    "fiber": r"psyllium|inulin|methylcellulose|glucomannan|pectin|guar|beta-glucan",
    "probiotics": r"acidophilus|rhamnosus|plantarum|bifidobacterium|saccharomyces|boulardii|casei|"
    r"reuteri|bulgaricus",
}


def _exact(question: str, ingredients: list[str]) -> list[str]:
    """Members of a family named in the question. A study must name them too."""
    found = [re.search(_FAMILIES[k], question, re.I) for k in ingredients if k in _FAMILIES]
    return [m.group() for m in found if m]


def search(
    question: str, ingredients: list[str], topics: list[str], term: str = ""
) -> tuple[list[Study], str]:
    """Studies on all of these ingredients and any of these topics, best first, and how we
    searched. ``term`` is a topic in the person's own words, for one outside our list."""
    studies = get_graph().studies.studies
    said, exact = set(words(term)), _exact(question, ingredients)
    rows = [
        i
        for i, s in enumerate(studies)
        if (not ingredients or set(ingredients) <= set(s.ingredients))
        and all(re.search(w, s.title, re.I) for w in exact)
        and (
            bool(set(topics) & set(s.topics)) if topics
            else said <= set(words(_text(s))) if said
            else bool(ingredients)
        )
    ]  # fmt: skip
    if not rows:
        return [], "words"
    query = words(question)
    index = _words()
    by_words = sorted(rows, key=lambda i: (-index.score(query, i), i))
    # Papers with a clear finding, stronger designs and newer papers get a ranking of their own.
    by_design = sorted(
        rows,
        key=lambda i: (studies[i].result == "unclear", _KIND[studies[i].kind], -studies[i].year, i),
    )
    by_meaning = _meaning(question, rows)
    order = fuse(by_words, by_design, *([by_meaning] if by_meaning else []))
    return [studies[i] for i in order], "meaning and words" if by_meaning else "words"
