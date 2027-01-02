"""The nutrition graph: what one open textbook says, stored with its page numbers in SQLite.

    nutrient -does, lack, excess-> point        food -holds (amount)-> nutrient
    nutrient -short-> group of people           nutrient -helps, blocks-> nutrient

`nutrition.sqlite` is made by `nutrition_build.py` from the book and `nutrition.yaml`. Nutrients use
the same keys as the supplement graph, so an answer here can go on to products, listed medicine
interactions and studies there. Products are not copied in: they change, and stay in one place.
"""

from __future__ import annotations

import re
import sqlite3
from functools import cached_property, lru_cache
from pathlib import Path
from threading import Lock
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel

from src.supplements import finder
from src.supplements.models import DATA_DIR

DATABASE, SOURCE_FILE = DATA_DIR / "nutrition.sqlite", DATA_DIR / "nutrition.yaml"
Kind = Literal["does", "lack", "excess", "short", "helps", "blocks", "note"]
SAYS = {
    "does": "is needed for",
    "lack": "when too low can lead to",
    "excess": "when too high can lead to",
    "short": "often runs short in",
    "helps": "helps the body take in",
    "blocks": "can block the uptake of",
}
Sex = Literal["man", "woman"]


class Fact(BaseModel):
    of: str  # nutrient or component
    kind: Kind
    to: str  # a point, a group or another nutrient. Empty for a note
    page: int
    quote: str


class Food(BaseModel):
    of: str
    name: str
    serving: str
    amount: float  # in the unit of the daily amount
    unit: str
    kind: Literal["m", "f", "d", "e", "p"]  # meat, fish, dairy, egg, plant
    page: int


class Target(BaseModel):
    of: str
    sex: Sex
    from_age: int
    to_age: int
    amount: float
    unit: str
    basis: str
    source: str
    url: str

    @property
    def text(self) -> str:
        return f"{self.amount:,g} {self.unit}"


class Passage(BaseModel):
    id: int
    page: int
    section: str
    text: str


class Named(BaseModel):
    """A point, group or goal, with the words people use for it."""

    key: str
    name: str
    words: str
    needs: list[str] = []
    page: int = 0
    quote: str = ""


class Seen(BaseModel):
    of: str
    name: str
    url: str
    price: str


class Nutrition:
    """Look-ups over the database. Opened read-only."""

    def __init__(self, path: Path = DATABASE) -> None:
        self._db = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = Lock()

    def rows(self, sql: str, *values: Any) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._db.execute(sql, values)]

    @cached_property
    def about(self) -> dict[str, str]:
        return {r["key"]: r["value"] for r in self.rows("SELECT key, value FROM about")}

    @cached_property
    def names(self) -> dict[str, tuple[str, str]]:
        """Every nutrient and component: its name, and the pattern that finds it in a question."""
        found = self.rows(
            "SELECT key, name, words FROM node WHERE kind = 'nutrient' ORDER BY rowid"
        )
        return {r["key"]: (r["name"], r["words"]) for r in found}

    def _named(self, kind: str) -> dict[str, Named]:
        rows = self.rows(
            "SELECT key, name, words, needs, page, quote FROM node WHERE kind = ? ORDER BY rowid",
            kind,
        )
        return {r["key"]: Named(**{**r, "needs": r["needs"].split()}) for r in rows}

    @cached_property
    def points(self) -> dict[str, Named]:
        return self._named("point")

    @cached_property
    def groups(self) -> dict[str, Named]:
        return self._named("group")

    @cached_property
    def goals(self) -> dict[str, Named]:
        return self._named("goal")

    def facts(self, of: str, *kinds: str) -> list[Fact]:
        """Links that start at this nutrient."""
        found = self.rows("SELECT of_, kind, to_, page, quote FROM fact WHERE of_ = ?", of)
        return [_fact(r) for r in found if not kinds or r["kind"] in kinds]

    def into(self, to: str, *kinds: str) -> list[Fact]:
        """Links that end at this point, group or nutrient."""
        found = self.rows("SELECT of_, kind, to_, page, quote FROM fact WHERE to_ = ?", to)
        return [_fact(r) for r in found if not kinds or r["kind"] in kinds]

    def foods(self, of: str) -> list[Food]:
        """Foods in the book's table for this nutrient, most first."""
        rows = self.rows(
            "SELECT of_ AS 'of', name, serving, amount, unit, kind, page FROM food WHERE of_ = ? "
            "ORDER BY amount DESC", of,
        )  # fmt: skip
        return [Food(**r) for r in rows]

    def targets(self, of: str) -> list[Target]:
        rows = self.rows(
            "SELECT of_ AS 'of', sex, from_age, to_age, amount, unit, basis, source, url "
            "FROM target WHERE of_ = ?", of,
        )  # fmt: skip
        return [Target(**r) for r in rows]

    def target(self, of: str, sex: Sex, age: int) -> Target | None:
        found = self.targets(of)
        return next((t for t in found if t.sex == sex and t.from_age <= age <= t.to_age), None)

    def seen(self, of: str) -> Seen | None:
        rows = self.rows("SELECT of_ AS 'of', name, url, price FROM seen WHERE of_ = ?", of)
        return Seen(**rows[0]) if rows else None

    # ---- The book's text ----

    def passages(self, ids: list[int]) -> list[Passage]:
        marks = ",".join("?" * len(ids))
        rows = self.rows(f"SELECT id, page, section, text FROM passage WHERE id IN ({marks})", *ids)
        found = {r["id"]: Passage(**r) for r in rows}
        return [found[i] for i in ids]

    def by_words(self, words: list[str], limit: int = 30) -> list[int]:
        """Passage numbers, best first, by FTS5's BM25. Each word is quoted, so it is only text."""
        if not words:
            return []
        query = " OR ".join(f'"{w}"' for w in dict.fromkeys(words) if w.isalnum())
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

    def size(self) -> dict[str, int]:
        count = lambda table: self.rows(f"SELECT count(*) AS n FROM {table}")[0]["n"]  # noqa: E731
        return {
            "nutrients_and_components": len(self.names),
            "facts": count("fact"),
            "food_amounts": count("food"),
            "daily_amounts": count("target"),
            "passages": count("passage"),
            "points": len(self.points),
            "groups": len(self.groups),
        }


def _fact(row: dict[str, Any]) -> Fact:
    return Fact(
        of=row["of_"], kind=row["kind"], to=row["to_"], page=row["page"], quote=row["quote"]
    )


@lru_cache(maxsize=1)
def get_nutrition() -> Nutrition:
    return Nutrition()


# ---- Foods a person eats -----------------------------------------------------------------------

Diet = Literal["everything", "vegetarian", "vegan"]
DIETS: dict[str, str] = {"everything": "mfdep", "vegetarian": "dep", "vegan": "p"}
# An allergy, as finder.py names it: the kinds of food it rules out, then words in a food's name.
_RULED_OUT = {
    "fish_allergy": ("f", r"(?!)"),
    "milk": ("d", r"(?!)"),
    "egg": ("e", r"(?!)"),
    "soy": ("", r"soy|tofu|edamame|margarine"),
    "nuts": ("", r"nuts?\b|almond|cashew|peanut"),
    "gluten": ("", r"cereal|bread|bagel|oat|couscous|barley"),
}


def suits(name: str, kind: str, diet: str, allergies: set[str], said: str = "") -> bool:
    """False for a food outside the diet, or one an allergy rules out. ``said`` is the person's own
    words on allergies, so "allergic to strawberries" counts as well."""
    if kind not in DIETS[diet]:
        return False
    low = name.lower()
    for a in allergies & {*_RULED_OUT}:
        kinds, words = _RULED_OUT[a]
        if kind in kinds or re.search(words, low):
            return False
    named = {w.rstrip("s") for w in re.findall(r"[a-z]{4,}", said)}
    return not named & {w.rstrip("s") for w in re.findall(r"[a-z]{4,}", low)}


def allergy_words(text: str) -> tuple[set[str], str]:
    """The allergies in what a person wrote, as finder.py names them, and those sentences."""
    low = text.lower().replace("’", "'")
    said = " ".join(
        re.findall(r"[^.;!?]*(?:allerg|celiac|coeliac|intoleran|can't eat|avoid)[^.;!?]*", low)
    )
    found = {k for k, words in finder._ALLERGENS.items() if re.search(rf"\b(?:{words})\b", said)}
    if re.search(r"c(?:o)?eliac", said):
        found.add("gluten")
    return found, said
