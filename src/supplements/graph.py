"""The supplement graph: products, ingredients, needs, medicines, side effects and studies, joined.

    product -contains-> ingredient -may help (NIH)-> need
                        ingredient -interacts with (NIH, iDISK)-> medicine
                        ingredient -reported side effect (iDISK)-> effect
                        study -tested-> ingredient, study -looked at-> topic

Every link names its source. The stored part (`graph.json`, `studies.json`) is made by
`graph_build.py`. NIH links come from `guide.yaml` and product links from the inventory, so a change
there shows up here at once.

What the sources are worth: NIH's words decide what may be suggested. iDISK has no ratings, so its
links can only hold something back or be shown as "listed". A study is quoted, never summed up.
"""

from __future__ import annotations

import re
from collections import defaultdict
from functools import cached_property, lru_cache
from typing import Literal, TypeVar

import yaml
from pydantic import BaseModel, Field

from src.supplements.models import DATA_DIR, Supplement, get_guide, get_inventory

GRAPH_FILE, STUDIES_FILE = DATA_DIR / "graph.json", DATA_DIR / "studies.json"
IDISK = "https://github.com/houyurain/iDISK2.0"
IDISK_NAME = "iDISK 2.0, from Memorial Sloan Kettering's herb database"
Result = Literal["helped", "no_difference", "mixed", "unclear"]
RESULTS = {
    "helped": "The authors report a benefit.",
    "no_difference": "The authors found no clear benefit.",
    "mixed": "The authors report a benefit on some measures and not on others.",
    "unclear": "The authors don't state a clear result, or say more research is needed.",
}


# ---- What graph.yaml holds --------------------------------------------------------------------


class More(BaseModel):
    name: str
    match: list[str]
    idisk: str = ""
    unless: str = ""  # longer names that only look like this one
    by_name: bool = False  # the product's own name counts, not only its ingredient list
    part_of: str = ""  # the NIH entry that covers it


class Medicines(BaseModel):
    name: str
    idisk: list[str]
    words: str = ""  # empty: use the words of the same key in guide.yaml


class Effect(BaseModel):
    name: str
    idisk: str
    words: str


class Topic(BaseModel):
    name: str
    words: str


class Settings(BaseModel):
    more: dict[str, More]
    idisk: dict[str, str]
    medicines: dict[str, Medicines]
    listed_for: dict[str, list[str]]
    effects: dict[str, Effect]
    topics: dict[str, Topic]


@lru_cache(maxsize=1)
def settings() -> Settings:
    text = (DATA_DIR / "graph.yaml").read_text(encoding="utf-8")
    return Settings.model_validate(yaml.safe_load(text))


@lru_cache(maxsize=1)
def names() -> dict[str, tuple[str, list[str]]]:
    """Every ingredient we can name, with the words that stand for it. NIH entries come first."""
    known = {k: (e.name, e.match) for k, e in get_guide().ingredients.items()}
    return known | {k: (m.name, m.match) for k, m in settings().more.items()}


# ---- What the build writes --------------------------------------------------------------------


class Link(BaseModel):
    of: str  # ingredient
    to: str  # medicine group, effect or need
    named: list[str] = Field(default_factory=list)  # the medicines iDISK names
    basis: Literal["people", "lab", ""] = ""  # what it rests on, if the source says


class NihLink(Link):
    """An interaction a person took from an NIH fact sheet, in NIH's words."""

    quote: str
    url: str
    every: bool = False  # it holds for the whole kind of medicine, not only the ones named


class Links(BaseModel):
    idisk: dict[str, list[str]]
    medicines: list[Link]
    effects: list[Link]
    listed_for: list[Link]


class Study(BaseModel):
    pmid: str
    title: str
    journal: str
    year: int
    kind: str
    ingredients: list[str]  # named in the title
    topics: list[str]  # named in the title or the quote
    quote: str  # one sentence of the abstract, word for word
    result: Result

    @property
    def url(self) -> str:
        return f"https://pubmed.ncbi.nlm.nih.gov/{self.pmid}/"


class Studies(BaseModel):
    years: tuple[int, int]
    found: dict[str, int]  # all studies PubMed has for the ingredient; we keep the closest ones
    studies: list[Study]


# ---- Reading a sentence -----------------------------------------------------------------------

_NONE = re.compile(
    r"\bno (?:\w+ ){0,3}(?:effects?|benefits?|differences?|improvements?|evidence|changes?|"
    r"impact|influence|associations?|reductions?|increases?|efficacy|advantage)\b|"
    r"\b(?:did|does|do|was|were|is|are|has|have|had|could|can|may|might|would)(?:\s+not|n[o']t)\b"
    r"[^.;]{0,60}\b(?:improv\w+|affect\w*|reduc\w+|increas\w+|effect\w*|benefi\w+|differ\w*|"
    r"chang\w+|prevent\w*|lower\w*|alter\w*|enhanc\w+|support\w*|significant\w*|recommend\w*|"
    r"associat\w+|show\w*|influenc\w+|superior|decreas\w+|alleviat\w+|modif\w+|impact|provide\w*|"
    r"slow\w*|delay\w*|"
    r"result\w*|help\w*|better|confirm\w*|reach|exert|shorten|modulate)\b|"
    r"\bnot (?:significantly|superior|better|effective)\b|"
    r"\bfailed to\b|\bineffective\b|\black of (?:an? )?(?:effect|benefit|efficacy)|\bnor\b|"
    r"\bwithout (?:any )?(?:significant )?(?:effects?|improv\w+|benefits?|changes?)\b|"
    r"\b(?:little|minimal) (?:to no )?(?:effect|benefit|evidence)|\bneither\b",
    re.I,
)
_GOOD = re.compile(
    r"\b(?:improv\w+|reduc(?:e[sd]?|ed|ing|tions?)|decreas\w+|lower(?:s|ed|ing)?|alleviat\w+|"
    r"enhanc\w+|effective(?:ly|ness)?|efficac\w+|benefi\w+|reliev\w+|attenuat\w+|ameliorat\w+|"
    r"promising|protect\w*|superior|favou?rabl[ey]|prevent(?:s|ed|ing)?|help(?:s|ed|ful)?|"
    r"accelerat\w+|positive (?:effects?|impact|influence)|useful|shorten\w*|advantage\w*|"
    r"increas\w+|well[- ]tolerated and)\b",
    re.I,
)
_UNSURE = re.compile(
    r"\b(?:insufficient|inconclusive|inconsistent|unclear|uncertain|conflicting|limited evidence|"
    r"evidence (?:is|was|remains) (?:\w+ )?(?:limited|weak|low|lacking|scarce)|"
    r"(?:very )?low[- ](?:quality|certainty)|more (?:research|studies|evidence|trials)|"
    r"(?:further|additional|future|larger) (?:\w+[- ,]*){0,4}(?:research|studies|trials|evidence)|"
    r"cannot (?:be )?(?:draw|conclu\w+|confirm\w*|recommend\w*)|warrant\w*|not (?:be )?possible|"
    r"scarce|lacking|lack of (?:[\w-]+ ){0,3}evidence|"
    r"no (?:firm|definitive|clear|robust|strong) (?:conclusions?|evidence))\b",
    re.I,
)
_BAD = re.compile(
    r"\b(?:increas\w+|higher|elevat\w+) (?:the )?(?:\w+ ){0,2}(?:risk|mortality|incidence|harm)|"
    r"\badverse (?:effect|event)s?\b[^.;]{0,30}\b(?:more|increas|higher)",
    re.I,
)


_SAFETY = re.compile(
    r"\b(?:adverse|side)[- ](?:events?|effects?|reactions?)|\bsafety\b|tolera\w+", re.I
)
_BUT_NOT = re.compile(r"\b(?:but|yet|though|and) not\b", re.I)
_TURN = re.compile(r"\b(?:but|although|however|while|whereas|though|yet|except)\b", re.I)


def result_of(quote: str) -> Result:
    """What one sentence of a conclusion says. Doubtful wording counts as unclear."""
    if _UNSURE.search(quote):
        return "unclear"
    none = _NONE.search(quote)
    left = _NONE.sub(" ", quote)
    good = bool(_GOOD.search(left)) and not _BAD.search(left)
    if good and (_BUT_NOT.search(quote) or (none and _TURN.search(quote))):
        return "mixed"
    if none:
        return "unclear" if _SAFETY.search(quote) else "no_difference"
    return "helped" if good else "unclear"


@lru_cache(maxsize=1)
def _topic_patterns() -> dict[str, re.Pattern[str]]:
    return {k: re.compile(t.words, re.I) for k, t in settings().topics.items()}


def topics_in(text: str) -> list[str]:
    return [k for k, p in _topic_patterns().items() if p.search(text)]


def _word(word: str) -> str:
    return rf"(?<![a-z0-9]){re.escape(word.lower())}s?(?![a-z0-9])"


@lru_cache(maxsize=1)
def _name_patterns() -> dict[str, re.Pattern[str]]:
    return {
        k: re.compile("|".join(_word(m) for m in [n, *match])) for k, (n, match) in names().items()
    }


def ingredients_in(text: str) -> list[str]:
    text, more = text.lower().replace("’", "'"), settings().more
    found = []
    for k, p in _name_patterns().items():
        other = more[k].unless if k in more else ""
        if p.search(re.sub(other, " ", text) if other else text):
            found.append(k)
    return found


# ---- The graph --------------------------------------------------------------------------------


class Graph:
    """Look-ups in both directions over the stored links, the NIH guide and the inventory."""

    def __init__(self, links: Links, studies: Studies) -> None:
        self.links, self.studies = links, studies

    @cached_property
    def contents(self) -> dict[str, list[str]]:
        """Ingredients in each product: those with an NIH page, then the others we can name."""
        more = [k for k in names() if k not in get_guide().ingredients]
        by_name = {k for k, m in settings().more.items() if m.by_name}
        out = {}
        for p in get_inventory().products:
            label = " | ".join(i.name for i in p.ingredients)
            found = {*ingredients_in(label), *(by_name & {*ingredients_in(p.name)})}
            out[p.sku] = [*p.guide, *(k for k in more if k in found)]
        return out

    @cached_property
    def products(self) -> dict[str, list[Supplement]]:
        rows: dict[str, list[Supplement]] = defaultdict(list)
        inventory = get_inventory()
        for sku, keys in self.contents.items():
            for k in keys:
                rows[k].append(inventory.get(sku))  # type: ignore[arg-type]
        return rows

    @cached_property
    def medicines(self) -> dict[str, dict[str, Link]]:
        return _by_ingredient(self.links.medicines)

    @cached_property
    def effects(self) -> dict[str, dict[str, Link]]:
        return _by_ingredient(self.links.effects)

    @cached_property
    def listed_for(self) -> dict[str, dict[str, Link]]:
        return _by_ingredient(self.links.listed_for)

    @cached_property
    def by_ingredient(self) -> dict[str, list[Study]]:
        rows: dict[str, list[Study]] = defaultdict(list)
        for s in self.studies.studies:
            for k in s.ingredients:
                rows[k].append(s)
        return rows

    @cached_property
    def by_pmid(self) -> dict[str, Study]:
        return {s.pmid: s for s in self.studies.studies}

    def size(self) -> dict[str, int]:
        """What the graph holds, for status pages and docs."""
        guide = get_guide()
        uses = sum(len(e.uses) for e in guide.ingredients.values())
        cautions = sum(len(e.caution) for e in guide.ingredients.values())
        contains = sum(len(k) for k in self.contents.values())
        about = sum(len(s.ingredients) + len(s.topics) for s in self.studies.studies)
        listed = len(self.links.medicines) + len(self.links.effects) + len(self.links.listed_for)
        config = settings()
        return {
            "products": len(self.contents),
            "ingredients": len(names()),
            "studies": len(self.studies.studies),
            "needs_and_topics": len({*guide.purposes, *config.topics}),
            "medicines_and_conditions": len({*guide.people, *config.medicines}),
            "side_effects": len(config.effects),
            "links": uses + cautions + contains + about + listed,
        }

    def interactions(self, key: str, taking: set[str]) -> list[Link]:
        """Listed interactions between an ingredient and the medicine groups a person takes."""
        found = self.medicines.get(key, {})
        return [link for g, link in found.items() if g in taking]


L = TypeVar("L", bound=Link)


def _by_ingredient(links: list[L]) -> dict[str, dict[str, L]]:
    rows: dict[str, dict[str, L]] = defaultdict(dict)
    for link in links:
        rows[link.of][link.to] = link
    return rows


@lru_cache(maxsize=1)
def _medicine_patterns() -> dict[str, re.Pattern[str]]:
    """The words people use for each group, plus every single medicine iDISK names in it."""
    people, out = get_guide().people, {}
    for key, group in settings().medicines.items():
        if key == "enzymes":
            continue  # nobody takes an enzyme; see `Graph.medicines` for these links
        words = group.words or people[key].words
        single = [re.escape(n.lower()) for n in group.idisk if re.fullmatch(r"[A-Za-z0-9-]{6,}", n)]
        out[key] = re.compile("|".join([words, *(rf"\b{n}\b" for n in single)]), re.I)
    return out


def taking(text: str) -> set[str]:
    """Medicine groups named in what a person wrote."""
    return {k for k, p in _medicine_patterns().items() if p.search(text)}


@lru_cache(maxsize=1)
def get_graph() -> Graph:
    return Graph(
        Links.model_validate_json(GRAPH_FILE.read_text(encoding="utf-8")),
        Studies.model_validate_json(STUDIES_FILE.read_text(encoding="utf-8")),
    )


@lru_cache(maxsize=1)
def nih_interactions() -> dict[str, dict[str, NihLink]]:
    """Interactions a person took from NIH's fact sheets, where the other lists were silent."""
    rows = yaml.safe_load((DATA_DIR / "sources.yaml").read_text(encoding="utf-8"))["interactions"]
    return _by_ingredient(
        [NihLink(**{k: v for k, v in r.items() if k != "page"}, basis="people",
              url=f"https://ods.od.nih.gov/factsheets/{r['page']}/") for r in rows]
    )  # fmt: skip


def listed_interaction(key: str, groups: set[str], said: str) -> tuple[Link, bool] | None:
    """An interaction NIH or iDISK lists for this person, and whether to hold the item back for it.

    Held: iDISK names the whole kind of medicine, or the very one the person takes. When it names
    another medicine of the same kind, that is worth a note and no more.
    """
    for group, nih in nih_interactions().get(key, {}).items():
        if group in groups and (nih.every or any(n.lower() in said.lower() for n in nih.named)):
            return nih, True
    note = None
    for found in get_graph().interactions(key, groups):
        kinds = [n for n in found.named if is_kind(n)]
        if kinds or any(n.lower() in said.lower() for n in found.named):
            return found, True
        note = note or (found, False)
    return note


def is_kind(name: str) -> bool:
    """True for "Statins" or "Oral contraceptives", False for "Atorvastatin"."""
    return bool(
        re.search(r"s$|\b(?:agents?|drugs?|inhibitors?|products?|NSAIDs|antagonists?|depressant)\b",
                  name, re.I)
        or name in ("antibiotic", "Antiplatelet", "Antiretroviral", "Estrogen", "Insulin",
                    "Thyroid hormone", "Alcohol", "Ethanol", "Antiandrogen", "Lithium")
    )  # fmt: skip
