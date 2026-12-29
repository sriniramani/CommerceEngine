"""Which active ingredients each catalog item contains, and what we know about them."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml

from src.catalog.models import Product
from src.catalog.store import Catalog

DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "safety"
FDA_PATH = DATA_DIR / "fda_ingredients.json"
_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"

# Prescription and combination products members name when asked what they take.
COMBINATIONS = {
    "nyquil": ("acetaminophen", "dextromethorphan", "doxylamine"),
    "dayquil": ("acetaminophen", "dextromethorphan", "phenylephrine"),
    "excedrin": ("acetaminophen", "aspirin", "caffeine"),
    "tylenol pm": ("acetaminophen", "diphenhydramine"),
    "advil pm": ("ibuprofen", "diphenhydramine"),
    "aleve pm": ("naproxen sodium", "diphenhydramine"),
    "mucinex dm": ("guaifenesin", "dextromethorphan"),
    "robitussin dm": ("guaifenesin", "dextromethorphan"),
    "alka-seltzer": ("aspirin", "sodium bicarbonate"),
    "alka seltzer": ("aspirin", "sodium bicarbonate"),
    "percocet": ("acetaminophen",),
    "vicodin": ("acetaminophen",),
    "norco": ("acetaminophen",),
    "hydrocodone": ("acetaminophen",),
    "imodium multi-symptom": ("loperamide", "simethicone"),
}
# These hold a second medicine that our sources don't cover, so they also count as unrecognized.
PARTLY_COVERED = ("percocet", "vicodin", "norco", "hydrocodone")
_BLOOD_THINNERS = (
    r"blood.?thinners?|anti.?coagulants?|anti.?platelets?|warfarin|coumadin|jantoven|heparin|"
    r"enoxaparin|lovenox|dalteparin|fragmin|fondaparinux|arixtra|eliquis|apixaban|xarelto|"
    r"rivaroxaban|pradaxa|dabigatran|savaysa|edoxaban|plavix|clopidogrel|brilinta|ticagrelor|"
    r"effient|prasugrel|dipyridamole|aggrenox|cilostazol"
)
# Words around a medicine's name that don't name another medicine.
_FILLER = frozenset(
    "a an and any the my some this that it is was be no none nothing not nope i i'm i've take "
    "taking takes took using use on of in at also only just other mg mcg ml iu gram grams dose "
    "doses low high extra regular maximum strength baby adult children's daily day days week "
    "weekly month night nightly nighttime morning evening bedtime am pm once twice one two three "
    "times time hour hours sometimes occasionally needed tablet tablets tab tabs pill pills "
    "capsule capsules caplet caplets gelcap gelcaps gummy gummies chewable chewables liquid "
    "syrup cream gel ointment lotion patch patches spray drops drop inhaler powder packet "
    "coated enteric release extended delayed arthritis relief medicine medicines medication "
    "medications meds drug drugs prescription generic brand otc over counter hydrochloride hcl "
    "sodium sulfate succinate tartrate maleate citrate allergy allergies allergic related "
    "products product stuff anything called".split()
)
_LIST_BREAK = re.compile(r"[,;\n/+&]|\b(?:and|with|plus|or)\b")
_REASON = re.compile(r"\b(?:for|because|when|whenever|since|after|before|until|if|to)\b.*")
_CLASS_WORDS = {
    r"\bnsaids?\b|anti.?inflammator": "nsaid",
    r"salicylates?": "salicylate",
    r"(?:cortico)?steroids?": "corticosteroid",
}


def valid_unii(code: str) -> bool:
    """A UNII is 10 characters. The last is the sum of the first nine, modulo 36."""
    if len(code) != 10 or any(c not in _CHARS for c in code):
        return False
    return _CHARS[sum(_CHARS.index(c) for c in code[:9]) % 36] == code[9]


@dataclass(frozen=True)
class Ingredient:
    name: str
    unii: str | None = None  # None: not in the FDA list supplied, or its code is damaged there
    aliases: tuple[str, ...] = ()
    classes: tuple[str, ...] = ()
    counts_as: str | None = None
    interval_hours: int | None = None
    faa: Literal["go", "no_go"] | None = None
    faa_wait_hours: int | None = None
    faa_page: int | None = None
    note: str = ""

    @property
    def base(self) -> str:
        """The name used to find duplicates: dimenhydrinate counts as diphenhydramine."""
        return self.counts_as or self.name


@dataclass(frozen=True)
class Contents:
    """What a catalog item contains.

    ``printed``: the booklet names every ingredient. ``inferred``: worked out from the product.
    ``uncertain``: may contain. ``unknown``: a medicine or supplement we can't identify.
    ``none``: not a medicine.
    """

    basis: Literal["printed", "inferred", "uncertain", "unknown", "none"]
    ingredients: tuple[Ingredient, ...] = ()
    strengths: tuple[float | None, ...] = ()
    topical: bool = False
    supplement: bool = False
    interval_hours: int | None = None
    max_acetaminophen_units: int | None = None

    @property
    def names(self) -> list[str]:
        return [i.name for i in self.ingredients]

    @property
    def text(self) -> str:
        if self.basis == "none":
            return "Not a medicine"
        if self.basis == "unknown":
            return "Not printed in the booklet. Check the label."
        joined = ", ".join(self.names)
        if self.basis == "uncertain":
            return f"May contain {joined}. Check the label."
        return joined

    def strength_of(self, name: str) -> float | None:
        return next(
            (s for i, s in zip(self.ingredients, self.strengths, strict=True) if i.name == name),
            None,
        )


class Registry:
    def __init__(self, catalog: Catalog, data_dir: Path = DATA_DIR) -> None:
        def load(name: str) -> dict:
            return yaml.safe_load((data_dir / name).read_text(encoding="utf-8"))

        fda = json.loads((data_dir / FDA_PATH.name).read_text(encoding="utf-8"))
        self.fda = {e["name"]: e for e in fda}
        self.catalog = catalog
        self.ingredients: dict[str, Ingredient] = {}
        for name, row in load("ingredients.yaml").items():
            codes = self.fda[row["fda"]]["unii"] if "fda" in row else []
            self.ingredients[name] = Ingredient(
                name=name,
                unii=codes[0] if codes else None,
                aliases=tuple(row.get("aliases", ())),
                classes=tuple(row.get("classes", ())),
                counts_as=row.get("counts_as"),
                interval_hours=row.get("interval"),
                faa=row.get("faa"),
                faa_wait_hours=row.get("wait"),
                faa_page=row.get("page"),
                note=row.get("note", ""),
            )
        self._products = load("products.yaml")
        self._contents = {p.item_number: self._read(p) for p in catalog.products}
        words = {n: (n,) for n in self.ingredients}
        words |= {a: (i.name,) for i in self.ingredients.values() for a in i.aliases}
        words |= COMBINATIONS
        # Longest first, so "tylenol pm" is not read as "tylenol".
        self._words = sorted(words.items(), key=lambda kv: -len(kv[0]))

    def _read(self, p: Product) -> Contents:
        data, n = self._products, p.item_number
        supplement = n in data["supplements"] or p.category in data["supplement_sections"]
        spec = data["ingredients"].get(n)
        if spec is None:
            known = "unknown" if n in data["unknown"] or supplement else "none"
            return Contents(basis=known, supplement=supplement)
        uncertain = spec.endswith("?")
        found, strengths = [], []
        for part in spec.rstrip("? ").split(" + "):
            name, _, amount = part.rpartition(" ")
            if not re.fullmatch(r"\d+(?:\.\d+)?", amount) or part in self.ingredients:
                name, amount = part, ""
            found.append(self.ingredients[name])
            strengths.append(float(amount) if amount else None)
        printed = all(i.name.split()[0] in p.name.lower() for i in found)
        return Contents(
            basis="uncertain" if uncertain else "printed" if printed else "inferred",
            ingredients=tuple(found),
            strengths=tuple(strengths),
            topical=n in data["topical"],
            supplement=supplement,
            interval_hours=data["interval"].get(n),
            max_acetaminophen_units=data["max_acetaminophen_units"].get(n),
        )

    def contents(self, item_number: str) -> Contents:
        return self._contents[item_number]

    def items_with(self, ingredient: str) -> list[Product]:
        return [
            p for p in self.catalog.products if ingredient in self.contents(p.item_number).names
        ]

    def _scan(self, text: str) -> tuple[list[str], str]:
        rest, found = text.lower().replace("’", "'"), []
        for word, names in self._words:
            pattern = rf"(?<![\w-]){re.escape(word)}(?![\w-])"
            if re.search(pattern, rest):
                rest = re.sub(pattern, " , ", rest)
                found += [n for n in names if n not in found]
        return found, rest

    def find(self, text: str) -> list[str]:
        """Ingredient names mentioned in everyday text, including through brand names."""
        return self._scan(text)[0]

    def read_list(self, text: str) -> tuple[list[str], list[str]]:
        """Known ingredients, and what is left over that our sources don't cover.

        Nothing the member names is dropped in silence: a check must be able to say what it missed.
        """
        found, rest = self._scan(text)
        lowered = text.lower()
        unknown = [w for w in PARTLY_COVERED if re.search(rf"\b{w}\b", lowered)]
        for pattern in _CLASS_WORDS:
            rest = re.sub(pattern, " , ", rest)
        for part in _LIST_BREAK.split(rest):
            part = _REASON.sub("", part)
            words = re.findall(r"[^\W_][\w'-]*", part)
            left = [w for w in words if w not in _FILLER and not re.fullmatch(r"[\d.]+\w{0,3}", w)]
            if left:
                unknown.append(re.sub(r"\s+", " ", part).strip(" .!?'\"-()")[:80])
        return found, list(dict.fromkeys(unknown))

    def find_classes(self, text: str) -> list[str]:
        return [name for p, name in _CLASS_WORDS.items() if re.search(p, text.lower())]

    @staticmethod
    def is_blood_thinner(text: str) -> bool:
        return bool(re.search(_BLOOD_THINNERS, text.lower()))

    def lookup_fda(self, name: str) -> list[dict]:
        """Rows of the FDA list for an ingredient, ignoring salts such as "hydrochloride"."""
        name = name.lower().strip()
        known = self.find(name)
        words = [*known, name] if known else [name]
        return [
            e
            for e in self.fda.values()
            if any(re.match(rf"{re.escape(w)}(?![\w-])", e["name"]) for w in words if w)
        ]


@lru_cache(maxsize=4)
def get_registry(catalog: Catalog) -> Registry:
    return Registry(catalog)
