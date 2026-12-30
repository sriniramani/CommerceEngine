"""Read-only access to the catalog: lookup, search, policy facts and cart arithmetic.

Every price, item number and benefit rule shown anywhere in the app comes from here.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
from pathlib import Path

from src import tracing
from src.catalog.models import CatalogData, Fact, Product

DEFAULT_CATALOG_PATH = (
    Path(__file__).resolve().parents[2] / "data" / "catalog" / "healthspring_2026.json"
)
MAX_QUANTITY = 20

# Everyday words -> words printed in the catalog. Terms are matched against product
# names first and category names second.
CONCEPTS: dict[str, tuple[str, ...]] = {
    r"stuffy|stuffed|congest\w*|blocked nose|sinus": ("nasal decongest", "nasal", "sinus"),
    r"runny nose|sneez\w*|hay ?fever|allerg\w*|itchy eyes|pollen": ("category:allergy",),
    r"heart ?burn|acid|indigestion|reflux|gerd": ("category:antacids",),
    r"\bgas\b|gassy|bloat\w*": ("simethicone", "beano", "anti-gas"),
    r"diarrh\w*|the runs": ("anti-diarrheal", "imodium", "loperamide"),
    r"constipat\w*|laxative\w*": ("laxative", "stool softener", "docusate", "fiber"),
    r"head ?aches?|migraines?": ("acetaminophen", "ibuprofen", "migraine", "excedrin", "aspirin"),
    r"arthrit\w*|joint\w*": ("arthritis", "glucosamine", "diclofenac"),
    r"back ?(?:pain|ache)|sore back|lower back": ("back", "lidocaine", "heatwraps"),
    r"sore muscles?|muscle\w*|\baches?\b|achy": ("muscle", "menthol", "category:pain relief aids"),
    r"\bpain\b|painful|fever\w*(?! blister)": ("category:pain relievers",),
    r"cough\w*": ("cough", "tussin", "robitussin"),
    r"sore throat|throat": ("throat", "cepacol"),
    r"\bcolds?\b(?! sores?)|\bflu\b": ("category:cold & flu",),
    r"cold sores?|fever blisters?": ("cold sore", "category:cold sore"),
    r"chapped lips?|lip": ("category:cold sore",),
    r"sleep\w*|insomnia": ("category:sleep aids", "melatonin"),
    r"dry eyes?|red eyes?|eye drops?": ("eye drops", "tears"),
    r"ear ?wax|ears?\b": ("ear",),
    r"dentures?": ("denture",),
    r"tooth ?paste|teeth|tooth ?brush\w*|dental|gums?\b": ("category:dental",),
    r"dry mouth": ("dry mouth",),
    r"blood pressure (?:monitor|cuff|machine)|check my (?:blood )?pressure": (
        "blood pressure monitor",
    ),
    r"blood sugar|diabet\w*|glucose": ("category:diabetes care", "diabetic", "glucose"),
    r"fall(?:s|ing)?\b|grab bars?|shower|bath ?room|bath ?tub|toilet": ("category:bathroom",),
    r"incontinen\w*|bladder|leak\w*|adult (?:diapers?|briefs?)": ("category:incontinence",),
    r"cuts?\b|scrapes?|wounds?|bandages?|band-?aids?|first aid": (
        "adhesive bandage",
        "bandage",
        "category:first aid",
    ),
    r"athlete'?s foot|jock itch|ring ?worm|fung\w*": ("category:anti-fungal",),
    r"\bfoot\b|\bfeet\b|corns?|callus\w*|bunions?|insoles?": ("category:foot care",),
    r"hemorrhoids?|piles": ("category:hemorrhoidal",),
    r"motion sick\w*|car ?sick\w*|sea ?sick\w*": ("category:motion sickness",),
    r"quit smoking|stop smoking|nicotine|smok\w*": ("category:smoking",),
    r"(?:knee|ankle|wrist|elbow) ?(?:brace|support|pain)?s?|braces?|compression": (
        "category:supports & braces",
    ),
    r"lice\b": ("category:pediculicide",),
    r"yeast infection": ("category:anticandidal",),
    r"warts?": ("category:wart remover",),
    r"\bbugs?\b|mosquito\w*|insects?|ticks?\b": ("insect repellent", "insect"),
    r"omega": ("fish oil", "omega"),
    r"vitamins?|supplements?": ("category:vitamins",),
    r"sun ?(?:screen|burn|block)|dry skin|skin|lotion": ("category:skin & sun care",),
    r"protein|nutrition\w* (?:shake|drink)s?|shakes?": ("category:nutritional supplements",),
    r"thermometers?|temperature": ("thermometer",),
}

_COLD_SORE = re.compile(r"cold sores?|fever blisters?")
_COLD = re.compile(r"\bcolds?\b(?! sores?)")
CHILD_WORDS = (
    r"\b(?:child(?:ren)?|kids?|sons?|daughters?|infants?|toddlers?|pediatric|"
    r"grand(?:son|daughter|child|children|kid)s?|bab(?:y|ies)(?! aspirin))\b(?:'s)?"
)

_STOPWORDS = set(
    """a about add all am an and any anything are at be best buy can cheap cheapest could do does
    dollar dollars find for from get give good got has have help hello hi i id im in is it item
    items just like list looking me medicine more my need of on one or order out over please price
    prices sore
    product products recommend related relief sell show some something suggest take than that the
    their them there these thing things this to under up want what whats which with would you your
    less below max maximum around budget option options""".split()
)


def mentions_child(text: str) -> bool:
    return bool(re.search(CHILD_WORDS, text.lower()))


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def _word_hit(token: str, words: set[str]) -> bool:
    """Match whole words, allowing a plural "s" either way. Never matches substrings."""
    return token in words or token + "s" in words or (token[-1:] == "s" and token[:-1] in words)


@dataclass(frozen=True)
class CartLine:
    product: Product
    quantity: int

    @property
    def total_cents(self) -> int:
        return self.product.price_cents * self.quantity


@dataclass(frozen=True)
class CartTotal:
    lines: list[CartLine]
    subtotal_cents: int
    allowance_cents: int | None

    @property
    def remaining_cents(self) -> int | None:
        if self.allowance_cents is None:
            return None
        return self.allowance_cents - self.subtotal_cents


@dataclass(frozen=True)
class SearchFilters:
    max_price_cents: int | None = None
    exclude_part_b_d: bool = False
    exclude_dual_purpose: bool = False
    name_contains: tuple[str, ...] = field(default=())  # any one of these must be in the name


class Catalog:
    def __init__(self, data: CatalogData) -> None:
        self.data = data
        self._by_number = {p.item_number: p for p in data.products}
        self._facts = {f.ref_id: f for f in data.facts}
        self.categories = list(dict.fromkeys(p.category for p in data.products))

    @classmethod
    def load(cls, path: Path) -> Catalog:
        return cls(CatalogData.model_validate_json(path.read_text(encoding="utf-8")))

    @property
    def products(self) -> list[Product]:
        return self.data.products

    def get(self, item_number: str) -> Product | None:
        return self._by_number.get(str(item_number).strip().lstrip("#"))

    def fact(self, ref_id: str) -> Fact:
        return self._facts[ref_id]

    def facts_for(self, topic: str) -> list[Fact]:
        with tracing.span("catalog.facts", "retrieval", {"topic": topic}) as step:
            found = [f for f in self.data.facts if f.topic == topic]
            step.output = [f.quote for f in found]
        return found

    def resolve(self, ref_id: str) -> str | None:
        """Return the source text behind a citation, or None if the reference is unknown."""
        if ref_id.startswith("item:"):
            product = self.get(ref_id.removeprefix("item:"))
            return product.quote if product else None
        fact = self._facts.get(ref_id)
        return fact.quote if fact else None

    def search(
        self, query: str, filters: SearchFilters | None = None, limit: int | None = 5
    ) -> list[Product]:
        """Rank products for an everyday-language query, best match first."""
        filters = filters or SearchFilters()
        given = {"query": query, "max_price_cents": filters.max_price_cents, "limit": limit}
        with tracing.span("catalog.search", "retrieval", given) as step:
            found = self._rank(query, filters, limit)
            step.output = [p.quote for p in found[:25]]
            step.attributes["found"] = len(found)
        return found

    def _rank(self, query: str, filters: SearchFilters, limit: int | None) -> list[Product]:
        text = query.lower().replace("’", "'")
        # A cold is not a cold sore, though the two share a word.
        wants_sore, wants_cold = _COLD_SORE.search(text), _COLD.search(text)
        terms: list[str] = []
        for pattern, targets in CONCEPTS.items():
            if re.search(pattern, text):
                terms.extend(t for t in targets if t not in terms)
        # "vitamin d", "b12", "vitamin b 6": match the letter, which token search would drop.
        vitamins = [
            f"vitamin {letter}" + (f"-{number}" if letter == "b" and number else "")
            for letter, number in re.findall(
                r"\b(?:vitamin |(?=[bd]-?\d))([a-k])[- ]?(\d*)\b", text
            )
        ]
        tokens = {t for t in _tokens(text) if t not in _STOPWORDS and len(t) > 1}
        if wants_sore and not wants_cold:
            tokens -= _tokens(wants_sore[0])

        scored = []
        for index, p in enumerate(self.products):
            if not self._allowed(p, filters):
                continue
            name, category = p.name.lower(), p.category.lower()
            if wants_cold and not wants_sore and category.startswith("cold sore"):
                continue
            words = _tokens(f"{p.name} {p.strength}")
            score = 4.0 * sum(_word_hit(t, words) for t in tokens)
            score += 1.0 * sum(_word_hit(t, _tokens(category)) for t in tokens)
            score += 8.0 * sum(bool(re.search(rf"\b{v}(?![a-z-])", name)) for v in vitamins)
            for rank, term in enumerate(terms):
                weight = 3.0 - min(rank, 4) * 0.25
                if term.startswith("category:"):
                    score += weight if category.startswith(term[9:]) else 0
                elif re.search(rf"\b{re.escape(term)}", name):
                    score += weight
            if score > 0:
                scored.append((-score, p.part_b_d or p.dual_purpose, p.price_cents, index, p))
        # Drop matches far weaker than the best one, such as nasal spray for "bug spray".
        best = min((row[0] for row in scored), default=0.0)
        scored = [row for row in scored if row[0] <= best * 0.45]
        scored.sort(key=lambda row: row[:4])
        return [row[4] for row in scored[:limit]]

    @staticmethod
    def _allowed(p: Product, f: SearchFilters) -> bool:
        if f.max_price_cents is not None and p.price_cents > f.max_price_cents:
            return False
        if (f.exclude_part_b_d and p.part_b_d) or (f.exclude_dual_purpose and p.dual_purpose):
            return False
        return not f.name_contains or any(t in p.name.lower() for t in f.name_contains)

    def total(self, items: Mapping[str, int], allowance_cents: int | None = None) -> CartTotal:
        """Exact cart total. Raises on unknown items and out-of-range quantities."""
        lines = []
        for number, quantity in items.items():
            product = self.get(number)
            if product is None:
                raise KeyError(f"Item {number} is not in the catalog")
            if not 1 <= quantity <= MAX_QUANTITY:
                raise ValueError(f"Quantity must be between 1 and {MAX_QUANTITY}")
            lines.append(CartLine(product, quantity))
        return CartTotal(lines, sum(line.total_cents for line in lines), allowance_cents)


def quarter_end(today: date) -> date:
    """Last day of the benefit quarter that contains ``today``."""
    return {
        1: date(today.year, 3, 31),
        2: date(today.year, 6, 30),
        3: date(today.year, 9, 30),
        4: date(today.year, 12, 31),
    }[(today.month - 1) // 3 + 1]


@lru_cache(maxsize=4)
def _load_cached(path: str) -> Catalog:
    return Catalog.load(Path(path))


def get_catalog() -> Catalog:
    """The active catalog. Set ``CATALOG_PATH`` to use another file with the same schema."""
    return _load_cached(os.environ.get("CATALOG_PATH") or str(DEFAULT_CATALOG_PATH))
