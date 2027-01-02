"""What official pages say: NIH fact sheets and Nutrition.gov, for the RAG and the graph.

`sources.sqlite` is made by `sources_build.py` from the sites marked `read` in `sources.yaml`.
Ingredients use the same keys as the supplement graph, so these links meet it there:

    ingredient -does, amount, foods, short, lack, health, excess, interacts-> passage
    ingredient -interacts-> kind of medicine

`find` narrows by link first (graph), then ranks by words and by meaning (RAG). It only quotes.
`add_to` puts the quotes and links into an answer from either graph. Next to products it adds only
warnings about the person's own medicines, never what an ingredient may do for a disease.
"""

from __future__ import annotations

import logging
import re
import sqlite3
from functools import cached_property, lru_cache
from pathlib import Path
from threading import Lock
from typing import Any, Literal

import numpy as np
import yaml
from pydantic import BaseModel, ConfigDict, Field

from src.security.pii_redactor import redact_pii
from src.supplements import evidence, finder
from src.supplements.graph import names, settings
from src.supplements.graph_rag import Answer, Edge, Node, Said, gate, link
from src.supplements.models import DATA_DIR
from src.supplements.nutrition_text import sentences

logger = logging.getLogger(__name__)
DATABASE, SOURCES_FILE = DATA_DIR / "sources.sqlite", DATA_DIR / "sources.yaml"
NEAR = 0.45  # this close in meaning counts when half the question's words are there too
SURE = 0.52  # this close is enough for a passage linked to the ingredient asked about
SAYS = {
    "does": "what it does",
    "amount": "how much people need",
    "foods": "foods that hold it",
    "short": "who runs short",
    "lack": "too little",
    "health": "health effects studied",
    "excess": "safety",
    "interacts": "medicines",
}
WARNS = ("interacts", "excess")


class Source(BaseModel):
    """One site, and what we may do with it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    key: str
    name: str
    home: str = Field(pattern=r"^https://")
    use: Literal["read", "held", "link"]
    offers: str
    why: str
    hosts: list[str] = []
    pause: float = Field(1, ge=1)
    license: str = ""


@lru_cache(maxsize=1)
def registry() -> dict[str, Source]:
    data = yaml.safe_load(SOURCES_FILE.read_text(encoding="utf-8"))
    return {k: Source(key=k, **v) for k, v in data["sources"].items()}


class Pages:
    """Look-ups over the database. Opened read-only."""

    def __init__(self, path: Path = DATABASE) -> None:
        self._db = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = Lock()

    def rows(self, sql: str, *values: Any) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._db.execute(sql, values)]

    def linked(self, keys: list[str], kinds: tuple[str, ...]) -> list[int]:
        """Passages these ingredients link to, for these kinds of link, or any."""
        sql = f"SELECT DISTINCT passage FROM link WHERE of_ IN ({_marks(keys)})"
        if kinds:
            sql += f" AND kind IN ({_marks(kinds)})"
        return [r["passage"] for r in self.rows(f"{sql} ORDER BY passage", *keys, *kinds)]

    def medicines(self, key: str) -> list[dict[str, Any]]:
        """Kinds of medicine the pages name for this ingredient, with the sentence."""
        return self.rows(
            "SELECT l.to_ AS medicine, l.quote, l.passage, g.url, g.title FROM link l "
            "JOIN passage p ON p.id = l.passage JOIN page g ON g.id = p.page "
            "WHERE l.of_ = ? AND l.to_ != '' ORDER BY g.reader, l.passage", key,
        )  # fmt: skip

    def by_words(self, words: list[str], limit: int = 200) -> list[int]:
        query = " OR ".join(f'"{w}"' for w in dict.fromkeys(words) if w.isalnum())
        if not query:
            return []
        found = self.rows(
            "SELECT rowid AS id FROM passage_words WHERE passage_words MATCH ? "
            "ORDER BY bm25(passage_words) LIMIT ?", query, limit,
        )  # fmt: skip
        return [r["id"] for r in found]

    @cached_property
    def vectors(self) -> tuple[list[int], np.ndarray] | None:
        rows = self.rows("SELECT passage, data FROM vector ORDER BY passage")
        if not rows:
            return None
        matrix = np.stack([np.frombuffer(r["data"], dtype=np.float16) for r in rows])
        return [r["passage"] for r in rows], matrix.astype(np.float32)

    def passages(self, ids: list[int]) -> list[dict[str, Any]]:
        rows = self.rows(
            "SELECT p.id, p.kind, p.section, p.text, p.url, g.title, g.source, g.reviewed, "
            f"g.reader FROM passage p JOIN page g ON g.id = p.page WHERE p.id IN ({_marks(ids)})",
            *ids,
        )
        found = {r["id"]: r for r in rows}
        return [found[i] for i in ids]

    def size(self) -> dict[str, int]:
        count = lambda table: self.rows(f"SELECT count(*) AS n FROM {table}")[0]["n"]  # noqa: E731
        return {t: count(t) for t in ("page", "passage", "link", "vector")}


def _marks(values: Any) -> str:
    return ",".join("?" * len(values))


@lru_cache(maxsize=1)
def get_pages() -> Pages:
    return Pages()


# ---- Find ----------------------------------------------------------------------------------------

_KINDS = (
    ("interacts", r"interact\w*|(?:taken?|mix|combine) .{0,30}with|medicines?\b|medications?\b"),
    ("amount", r"how (?:much|many)\b|\brda\b|recommended (?:amount|intake)|daily (?:amount|need)"),
    ("excess", r"too much|harmful|\btoxic|side effects?|\bsafe\b|safety|upper limit|high doses?"),
    ("short", r"who (?:is|are|runs?|needs?)|at risk|run short|more likely"),
    ("lack", r"deficien\w+|too little|(?:not|n't) (?:get |have )?enough|shortage"),
    ("foods", r"\bfoods?\b|\bsources?\b|\b(?:rich|high) in\b"),
    ("health", r"\bhelps?\b|\bworks?\b|effective|good for|benefits?|evidence|stud(?:y|ies)|"
               r"\bfor (?:my |the )?[a-z]+"),
    ("does", r"what (?:is|are|does|do)\b|tell me about|\brole\b"),
)  # fmt: skip
_SKIP = set("the and for are what which does how much many that this with from have has can you "
            "your should get take who why when about there need needs not good best supplement "
            "supplements any their they them its more than into".split())  # fmt: skip


def kind_asked(question: str) -> str:
    low = question.lower().replace("’", "'")
    return next((k for k, words in _KINDS if re.search(words, low)), "")


def _terms(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z]{3,}|b\d{1,2}", text.lower()) if w not in _SKIP]


def _stem(word: str) -> str:
    return re.sub(r"(?:ing|ion|ed|es|s|e)$", "", word) if len(word) > 4 else word


def find(question: str, keys: list[str] | None = None, kinds: tuple[str, ...] = (),
         most: int = 2) -> list[tuple[dict[str, Any], str]]:  # fmt: skip
    """The passages that fit best, each with the sentences to quote. With ingredients, only
    passages linked to them count. Without, a passage must match closely or nothing is returned."""
    pages, terms = get_pages(), _terms(question)
    want = {_stem(t) for t in terms}
    allowed = set(pages.linked(keys, kinds)) if keys else None
    if allowed is not None and not allowed:
        return []
    if keys:  # the ingredient's own name is in every one of its passages
        own = {_stem(w) for k in keys for w in _terms(" ".join([names()[k][0], *names()[k][1]]))}
        want = want - own or want
    close: dict[int, float] = {}
    if finder.meaning_search() and (stored := pages.vectors):
        try:
            scores = stored[1] @ evidence._embedded(question)
            close = {i: float(s) for i, s in zip(stored[0], scores, strict=True)}
        except Exception as e:  # the network or the key; words still work
            logger.warning("Embedding failed (%s). Searching by words only.", type(e).__name__)
    ok = lambda i: allowed is None or i in allowed  # noqa: E731
    by_words = [i for i in pages.by_words(terms) if ok(i)]
    near = sorted(filter(ok, close), key=lambda i: -close[i])[:60]
    order = evidence.fuse(by_words, near) or sorted(allowed or [])
    out: list[tuple[dict[str, Any], str]] = []
    for p in pages.passages(order[:40]):
        have = {_stem(t) for t in _terms(f"{p['title']} {p['section']} {p['text']}")}
        share = len(want & have) / len(want) if want else 0
        near_enough = close.get(p["id"], 0) >= NEAR
        sure = bool(kinds and allowed) or share >= (0.5 if near_enough else 0.99)
        sure = sure or bool(keys and close.get(p["id"], 0) >= SURE)
        if (
            p["kind"] == "link"
            or not sure
            or any(p["section"] == q["section"] and p["title"] == q["title"] for q, _ in out)
        ):
            continue  # fmt: skip
        out.append((p, _window(p["text"], want)))
    asked = kind_asked(question)  # of those that fit, the ones on what was asked come first
    return sorted(out[:8], key=lambda row: row[0]["kind"] != asked)[:most]


def further(question: str, most: int = 3) -> list[Said]:
    """Government pages on this, from Nutrition.gov's directory. Links, not answers."""
    pages, want = get_pages(), {_stem(t) for t in _terms(question)}
    out: dict[str, Said] = {}
    for p in pages.passages(pages.by_words(_terms(question))):
        have = {_stem(t) for t in _terms(f"{p['section']} {p['text']}")}
        if p["kind"] == "link" and want and len(want & have) / len(want) >= 0.6:
            page = _said(p, p["text"])
            out.setdefault(p["url"], page.model_copy(update={"title": p["section"]}))
    return [*out.values()][:most]


def _window(text: str, want: set[str], size: int = 2) -> str:
    """The run of up to two whole sentences that holds the most of the question's words."""
    rows = sentences(text)
    runs = [rows[i : i + size] for i in range(max(1, len(rows) - size + 1))]
    return " ".join(max(runs, key=lambda r: len(want & {_stem(t) for t in _terms(" ".join(r))})))


def _said(p: dict[str, Any], text: str) -> Said:
    return Said(text=text, about=SAYS.get(p["kind"], p["section"].split(" / ")[-1]),
                title=p["title"], source=registry()[p["source"]].name, reviewed=p["reviewed"],
                url=p["url"])  # fmt: skip


def search(question: str) -> dict[str, Any]:
    """Quotes and links for one question, behind the same gate as both graphs."""
    question = redact_pii(question[:500]).redacted_text
    asked = link(question)
    if stopped := gate(question, "", asked):
        return {"status": stopped.status, "text": stopped.text, "quotes": [], "read_more": []}
    blank = Answer(status="none", text="")
    add_to(blank, question, asked.ingredients, {*asked.medicines})
    return {
        "status": "answered" if blank.official else "no_evidence",
        "quotes": [s.model_dump() for s in blank.official],
        "read_more": [s.model_dump() for s in blank.further],
    }


# ---- Into an answer ------------------------------------------------------------------------------


def add_to(answer: Answer, question: str, keys: list[str], medicines: set[str]) -> Answer:
    """Add what the official pages say, as quotes and as links in the graph."""
    asked = kind_asked(question)
    keys = keys[:2]
    picked: list[tuple[dict[str, Any], str]] = []
    nodes = {n.id: n for n in answer.nodes}

    def join(key: str, to: Node, says: str, url: str, quote: str, warns: bool) -> None:
        start = nodes.setdefault(
            f"ingredient:{key}",
            Node(id=f"ingredient:{key}", kind="ingredient", label=names()[key][0]),
        )
        nodes.setdefault(to.id, to)
        if any(e.start == start.id and e.end == to.id for e in answer.edges):
            return
        answer.edges.append(Edge(start=start.id, end=to.id, says=says, source="NIH", url=url,
                                 quote=quote, warns=warns))  # fmt: skip
        answer.paths.append(f"{names()[key][0]} {says} {to.label} (NIH)")

    for key in keys:
        told: set[str] = set()
        for m in get_pages().medicines(key):
            if m["medicine"] in medicines - told:
                told.add(m["medicine"])
                p = get_pages().passages([m["passage"]])[0]
                if all(q["id"] != p["id"] for q, _ in picked):
                    picked.append((p, m["quote"]))
                name = settings().medicines[m["medicine"]].name
                node = Node(id=f"medicine:{m['medicine']}", kind="medicine", label=name)
                join(key, node, "has a warning for", m["url"], m["quote"], True)
    if answer.offers:
        pass  # beside products, only what concerns this person's own medicines
    elif keys:
        found = find(question, keys, (asked,)) if asked else []
        picked += [f for f in found or find(question, keys) if f[0]["id"] not in
                   {p["id"] for p, _ in picked}]  # fmt: skip
    else:
        picked += find(question)
    for p, quote in picked[:3]:
        answer.official.append(_said(p, quote))
        for key in keys:
            if p["kind"] in SAYS and p["id"] in get_pages().linked([key], ()):
                label = f"{p['title']}: {SAYS[p['kind']]}"
                node = Node(id=f"page:{p['title']}:{p['kind']}", kind="page", label=label)
                join(key, node, "is covered in", p["url"], quote, p["kind"] in WARNS)
    answer.nodes = [*nodes.values()]
    if not answer.offers:
        answer.further = further(question)
    answer.steps.append(f"Official pages: {len(answer.official)} quotes")
    return answer
