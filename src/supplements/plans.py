"""Build a nutrition plan for one adult from the textbook graph, food first.

1. Gate      pregnancy, children, kidney or liver disease, cancer and treatment questions go to a
             clinician or dietitian. No plan is made.
2. Amounts   the daily amount of each nutrient for this age and sex.
3. Watch     what the book says people like this run short of, with the page, and what their goals
             draw on.
4. Food      two sample days chosen by code from the book's tables, within the diet, the allergies
             and the adult limits. One has fish, for the two days a week the book advises.
5. Gaps      a supplement only where step 3 names a nutrient AND the days leave it short. It must
             pass the finder's checks, and all of them together must pass the basket check.
6. Ask       what to take to a pharmacist, doctor or dietitian.

Fixed rules do all of it. The same answers always give the same plan, and no model is called.

    python -m src.supplements.plans --age 35 --sex woman --diet vegan
    python -m src.supplements.plans --examples docs/nutrition-plans.md
"""

from __future__ import annotations

import argparse
import math
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from src import tracing
from src.basket import check as check_together
from src.products import get_products
from src.security.injection_detector import detect_injection
from src.security.pii_redactor import redact_pii
from src.supplements import finder
from src.supplements.graph import ingredients_in
from src.supplements.models import Supplement, get_guide, in_mg
from src.supplements.nutrition import (
    Diet,
    Food,
    Nutrition,
    Sex,
    Target,
    allergy_words,
    get_nutrition,
    suits,
)
from src.supplements.nutrition_rag import BOOK, _and, _low, nutrients_in

Goal = Literal["bones", "immune", "digestion", "training"]
# A sample day that reaches this share leaves no gap worth a product. Below 1 because the book's
# tables list only some foods, so every share is too low.
ENOUGH = 0.75
MOST_TIMES = 5  # a nutrient with an adult limit: at most this many daily amounts in a serving
# The book's table for it lists animal foods only, so a share would mislead.
NOT_COUNTED = {"vitamin_a"}
SERVINGS, FISH_DAYS = 12, 2
FISH_QUOTE = (
    "The recommended consumption amount for seafood for adults is two 4-ounce servings per week.",
    747,
)
# Never chosen by code: a clinician decides after a test, or the amount matters to a medicine.
NOT_BY_US = {
    "iron": "Iron: ask for a blood test before taking it. Too much is harmful.",
    "potassium": "Potassium: food only. Tablets can be risky with some medicines and with weak "
    "kidneys.",
}
# Left out of the sample days: fish high in mercury, treats, juice that changes how some medicines
# work, and rows too special for every day. Liver and Brazil nuts drop out by the adult limits.
NOT_DAILY = set(
    "Swordfish|Chocolate ice cream|Dark chocolate|Grapefruit juice|Iodized salt|Ham|Whole milk|"
    "Fortified margarine|Unfortified cereal|Corn oil|Cheese|Enriched white rice".split("|")
)
# One food under several names in the book's tables.
SAME = {
    "2% milk": "Milk", "Skim milk": "Milk", "Fortified milk": "Milk", "Potatoes": "Potato",
    "Canned tuna": "Tuna", "Boiled spinach": "Spinach", "Raw spinach": "Spinach",
    "Orange juice": "Fortified orange juice", "Firm tofu": "Tofu with calcium sulfate",
    "Sardines": "Sardines with bones",
    "Soymilk": "Fortified soymilk",
    "Beef chuck": "Beef", "Beef round steak": "Beef", "Beef sirloin": "Beef",
    "Beef tenderloin": "Beef", "Top sirloin": "Beef", "Ground beef": "Beef",
    "Chicken breast": "Chicken", "Pork chop": "Pork", "Pork loin": "Pork",
    "Cheddar cheese": "Cheddar",
}  # fmt: skip
MOST = {"m": 1, "f": 1, "e": 1, "d": 3}  # servings of each kind in a day
# The adult limit for these counts supplements or additives only, so food doesn't use it up.
_NOT_FROM_FOOD = {"magnesium", "vitamin_e", "niacin", "folate"}
_REFER = ("kidney", "liver", "cancer", "immune_medicine")
_EATING = re.compile(
    r"anorexi|bulimi|eating disorder|binge|weight loss surgery|bariatric|dialysis", re.I
)


class PlanRequest(BaseModel):
    age: int = Field(ge=19, le=120)
    sex: Sex
    diet: Diet = "everything"
    goals: list[Goal] = Field(default_factory=list, max_length=4)
    about_me: str = Field(default="", max_length=500)  # medicines, conditions, allergies, habits
    monthly_budget: float | None = Field(default=None, ge=0, le=1000)  # dollars, supplements only


class Watch(BaseModel):
    key: str
    name: str
    amount: str
    why: str
    quote: str
    page: int
    short: bool  # the book says this group runs short. False: a goal draws on it
    foods: list[str]  # from the book's table, if it has one
    where: str = ""  # without a table, what the book says about its sources


class Serving(BaseModel):
    food: str
    serving: str
    gives: list[str]


class Cover(BaseModel):
    key: str
    nutrient: str
    amount: str
    basis: str
    share: int  # percent of the daily amount, from the sample day without fish
    share_fish: int | None = None


class Option(BaseModel):
    sku: str
    title: str
    nutrient: str
    amount: str
    directions: str
    price: str
    monthly_cents: int
    product_url: str
    label_warning: str
    california_warning: str = ""
    ask_first_if: list[str]


class Plan(BaseModel):
    status: Literal["ok", "refer", "emergency", "blocked"]
    text: str
    who: str = ""
    watch: list[Watch] = Field(default_factory=list)
    day: list[Serving] = Field(default_factory=list)
    fish_day: list[Serving] = Field(default_factory=list)
    cover: list[Cover] = Field(default_factory=list)
    low: list[str] = Field(default_factory=list)  # what both sample days give least of
    tips: list[str] = Field(default_factory=list)
    options: list[Option] = Field(default_factory=list)
    monthly_cost: str = ""
    left_out: list[str] = Field(default_factory=list)  # gaps with no product, and why
    ask: list[str] = Field(default_factory=list)
    steps: list[str] = Field(default_factory=list)
    notice: str = (
        "General information for healthy adults, not medical or dietary advice. Food amounts come "
        f"from tables in {BOOK} (University of Hawaiʻi at Mānoa, CC BY 4.0), which list only some "
        f"foods for each nutrient, so a real day gives more. Calories are not counted. "
        f"{finder.NOTICE}"
    )


def make(request: PlanRequest) -> Plan:
    """The plan. Nothing about the person is stored or sent anywhere."""
    given = {"age": request.age, "diet": request.diet, "goals": request.goals}
    with tracing.span("nutrition.plan", "agent", given) as step:
        plan = _make(request)
        step.output = {"status": plan.status, "steps": plan.steps,
                       "options": [o.sku for o in plan.options]}  # fmt: skip
    return plan


def _gate(about: str, person: finder.Person) -> Plan | None:
    if detect_injection(about).injection_detected:
        return Plan(status="blocked", text="Please list only medicines, conditions and allergies.")
    if found := finder.stop(about, get_guide()):
        emergency = found.status == "emergency"
        return Plan(status="emergency" if emergency else "refer", text=found.text)
    hit = next((f for f in _REFER if f in person.flags), None)
    if hit or _EATING.search(about):
        why = f"Someone who {get_guide().people[hit].name}" if hit else "This"
        return Plan(
            status="refer",
            text=f"{why} needs a plan from a dietitian or doctor. General amounts may not be "
            "right, so I won't make one.",
        )
    return None


def _make(r: PlanRequest) -> Plan:
    book, guide = get_nutrition(), get_guide()
    about = redact_pii(r.about_me).redacted_text
    person = finder.read_person(finder.as_sentence(about), guide)
    if stopped := _gate(about, person):
        stopped.steps = [f"Gate: {stopped.status}"]
        return stopped
    allergies, said = allergy_words(about)
    person.allergies |= allergies
    targets = {
        k: t for k in book.names if (t := book.target(k, r.sex, r.age)) is not None
    }  # fmt: skip
    menu = _menu(book, r.diet, allergies, said, targets)
    watch = _watch(r, about, book, targets, menu)
    first = {w.key for w in watch}
    day, share = _day(menu, targets, first, fish=False)
    fish_day, share_fish = _day(menu, targets, first, fish=True)
    if not any(f.kind == "f" for f in menu.values()):
        fish_day, share_fish = [], {}
    options, left_out, ask = _gaps(r, watch, targets, share, share_fish, person)
    cover = [
        Cover(key=k, nutrient=book.names[k][0], amount=t.text, basis=t.basis,
              share=round(100 * min(1, share.get(k, 0))),
              share_fish=round(100 * min(1, share_fish.get(k, 0))) if fish_day else None)
        for k, t in targets.items() if book.foods(k) and k not in NOT_COUNTED
    ]  # fmt: skip
    low = [f"{c.nutrient}: {_and([f.name for f in _fitting(book, c.key, menu)[:4]])}"
           for c in cover if max(c.share, c.share_fish or 0) < 50 and _fitting(book, c.key, menu)
           ]  # fmt: skip
    ask += _ask(person, options)
    cents = sum(o.monthly_cents for o in options)
    short = [w.name for w in watch if w.short]
    days = (
        "The sample days below come first. They leave" if fish_day
        else "The sample day below comes first. It leaves"
    )  # fmt: skip
    text = (
        f"People like this often run short of {_and(short)}. " if short
        else "The book names no nutrient that people like this often run short of. "
    ) + (
        f"{days} a gap that {len(options)} supplement{'s' if len(options) > 1 else ''} could fill."
        if options else f"{days.split('. ')[0]}. I suggest no supplement."
    )  # fmt: skip
    food = "eats everything" if r.diet == "everything" else f"{r.diet} diet"
    return Plan(
        status="ok", text=text, who=f"{r.sex.capitalize()}, {r.age}, {food}", watch=watch, day=day,
        fish_day=fish_day, cover=cover, low=low, tips=_tips(book, first, bool(fish_day)),
        options=options,
        monthly_cost=f"${cents / 100:.2f}" if options else "", left_out=left_out,
        ask=list(dict.fromkeys(ask)),
        steps=["Gate: allowed", f"Amounts: {len(targets)} nutrients", f"Watch: {len(watch)}",
               f"Food: {len(day)} servings from {len(menu)} that fit",
               f"Gaps: {len(options)} products, {len(left_out)} left out"],
    )  # fmt: skip


# ---- 3. Watch --------------------------------------------------------------------------------


def _watch(
    r: PlanRequest, about: str, book: Nutrition, targets: dict[str, Target],
    menu: dict[str, _Dish],
) -> list[Watch]:  # fmt: skip
    groups = [r.diet] if r.diet != "everything" else []
    if r.age > 50:
        groups.append("older")
    low = about.lower()
    for g in ("menstruating", "athletes", "low_sun"):
        if re.search(rf"\b(?:{book.groups[g].words})\b", low):
            groups.append(g)
    if "training" in r.goals and "athletes" not in groups:
        groups.append("athletes")
    found: dict[str, Watch] = {}

    def add(key: str, why: str, quote: str, page: int, short: bool) -> None:
        if key in found:
            return
        rows = _fitting(book, key, menu)
        foods = [f"{f.name} ({f.amount:,g} {f.unit} in {f.serving})" for f in rows]
        where = next((f.quote for f in book.facts(key, "note")), "") if not foods else ""
        amount = targets[key].text if key in targets else ""
        found[key] = Watch(key=key, name=book.names[key][0], amount=amount, why=why, quote=quote,
                           page=page, short=short, foods=foods[:4], where=where)  # fmt: skip

    for g in groups:
        for f in book.into(g, "short"):
            add(f.of, f"{book.groups[g].name} often run short", f.quote, f.page, True)
    if r.sex == "woman" and r.age <= 50 and "iron" not in found:
        fact = next(f for f in book.facts("iron", "short") if f.to == "menstruating")
        add(
            "iron", "Women under 51 need more than twice what men need", fact.quote, fact.page, True
        )
    for g in r.goals:
        goal = book.goals[g]
        for key in goal.needs:
            add(key, f"Your goal: {_low(goal.name)}", goal.quote, goal.page, False)
    return list(found.values())


# ---- 4. Food ---------------------------------------------------------------------------------


class _Dish(BaseModel):
    name: str
    serving: str
    kind: str
    gives: dict[str, tuple[float, str]]


def _over(key: str, amount: float, unit: str, room: float = 1) -> bool:
    """More than the adult daily limit, for nutrients whose limit counts food."""
    limits = get_guide().limits
    name = get_guide().limited(get_nutrition().names[key][0])
    if key in _NOT_FROM_FOOD or name not in limits:
        return False
    return (in_mg("", str(amount), unit) or 0) > limits[name] * room


def _fitting(book: Nutrition, key: str, menu: dict[str, _Dish]) -> list[Food]:
    """Foods in the book's table for this nutrient that the sample days could use."""
    return [f for f in book.foods(key) if SAME.get(f.name, f.name) in menu
            and f.name not in NOT_DAILY]  # fmt: skip


def _measure(serving: str, name: str) -> tuple[float, str] | None:
    """A printed serving as a number and a unit. 8 oz of a drink or yogurt is a cup."""
    if "cereal" in name.lower():
        return 1, "serving"  # the book prints ¾ cup, 1 cup and 1 serving for the same bowl
    m = re.fullmatch(r"([\d.]*)([½¼¾]?) ?(.*)", serving)
    if not m or not (m[1] or m[2]):
        return None
    many = float(m[1] or 0) + {"½": 0.5, "¼": 0.25, "¾": 0.75, "": 0}[m[2]]
    unit = m[3].rstrip("s")
    if unit == "oz" and re.search(r"milk|juice|yogurt", name, re.I):
        many, unit = many / 8, "cup"
    return many, unit


def _menu(
    book: Nutrition, diet: str, allergies: set[str], said: str, targets: dict[str, Target]
) -> dict[str, _Dish]:
    """Each food once, with everything the book's tables say one serving of it gives."""
    rows: dict[str, list[Food]] = {}
    for key in targets:
        for f in book.foods(key):
            if f.name not in NOT_DAILY and suits(f.name, f.kind, diet, allergies, said):
                rows.setdefault(SAME.get(f.name, f.name), []).append(f)
    menu = {}
    for name, found in rows.items():
        sizes = [f.serving for f in found]
        serving = max(sizes, key=lambda s: (sizes.count(s), -sizes.index(s)))
        base = _measure(serving, name)
        gives: dict[str, tuple[float, str]] = {}
        for f in found:
            this = _measure(f.serving, name)
            if f.serving == serving:
                scale = 1.0
            elif base and this and base[1] == this[1]:
                scale = base[0] / this[0]
            else:
                continue  # two measures we can't compare, such as 3 oz and a cup of chicken
            amount = f.amount * scale
            # Two rows for one food: count the smaller, so a day never looks better than it is.
            if f.of not in gives or amount < gives[f.of][0]:
                gives[f.of] = (amount, f.unit)
        if not any(_over(k, a, u) for k, (a, u) in gives.items()):
            menu[name] = _Dish(name=name, serving=serving, kind=found[0].kind, gives=gives)
    return menu


def _day(
    menu: dict[str, _Dish], targets: dict[str, Target], first: set[str], fish: bool
) -> tuple[list[Serving], dict[str, float]]:
    """Pick the serving that closes the most of what is still missing, again and again.

    Nutrients to watch count three times. The square root favours what the day has least of.
    Each food once, and only a few of each kind."""
    share = dict.fromkeys(targets, 0.0)
    picked: list[_Dish] = []
    kinds: dict[str, int] = {}

    def gain(d: _Dish) -> float:
        return sum(
            (3 if k in first else 1)
            * (math.sqrt(min(1, share[k] + a / targets[k].amount)) - math.sqrt(min(1, share[k])))
            for k, (a, _) in d.gives.items()
            if k not in NOT_COUNTED
        )

    def fits(d: _Dish) -> bool:
        if d in picked or (d.kind == "f" and not fish):
            return False
        if kinds.get(d.kind, 0) >= MOST.get(d.kind, 99):
            return False
        return not any(
            _over(k, share[k] * targets[k].amount + a, u) for k, (a, u) in d.gives.items()
        )

    while len(picked) < SERVINGS:
        left = [d for d in menu.values() if fits(d)]
        if fish and not kinds.get("f") and any(d.kind == "f" for d in left):
            left = [d for d in left if d.kind == "f"]
        best = max(left, key=lambda d: (round(gain(d), 6), d.name), default=None)
        if best is None or gain(best) < 0.05:
            break
        picked.append(best)
        kinds[best.kind] = kinds.get(best.kind, 0) + 1
        for k, (a, _) in best.gives.items():
            share[k] += a / targets[k].amount
    names = get_nutrition().names
    return [
        Serving(food=d.name, serving=d.serving,
                gives=[f"{names[k][0]} {a:,.3g} {u}" for k, (a, u) in d.gives.items()])
        for d in picked
    ], share  # fmt: skip


def _tips(book: Nutrition, first: set[str], fish: bool) -> list[str]:
    tips = []
    for key in sorted(first):
        for f in book.into(key, "helps", "blocks"):
            of, to = book.names[f.of][0], _low(book.names[key][0])
            tips.append(
                f"{of} helps the body take in {to}, so have them together (page {f.page})."
                if f.kind == "helps"
                else f"{of} can block the uptake of {to}, so don't have a lot of both at once "
                f"(page {f.page})."
            )  # fmt: skip
    if fish:
        tips.append(f'Use the fish day {FISH_DAYS} days a week. "{FISH_QUOTE[0]}" '
                    f"(page {FISH_QUOTE[1]})")  # fmt: skip
    return tips


# ---- 5. Gaps ---------------------------------------------------------------------------------


def _over_with_food(key: str, eaten_mg: float, p: Supplement) -> bool:
    """True when the product and the fuller sample day together pass the adult limit. For some
    nutrients the limit counts supplements only, and the product itself was already checked."""
    return _over(key, eaten_mg + (_holds(p, key) or 0), "mg")


def _holds(p: Supplement, key: str) -> float | None:
    """Milligrams of this nutrient in one serving of a product."""
    name = get_guide().limited(get_nutrition().names[key][0])
    known = get_guide().amounts(p).get(name)
    if known is not None:
        return known
    for i in p.ingredients:
        if key in ingredients_in(i.name):
            return in_mg(name, i.amount, i.unit)
    return None


def _vegan_ok(p: Supplement, diet: str) -> bool:
    if diet == "everything":
        return True
    said = " ".join([p.title, *p.label_marks, *p.label_claims]).lower()
    made_of = p.other_ingredients.lower()
    if re.search(r"gelatin|fish|beeswax" if diet == "vegan" else r"(?<!vegetable )gelatin|fish",
                 made_of):  # fmt: skip
        return False
    return bool(re.search(r"vegan|algae" if diet == "vegan" else r"vegan|vegetarian|algae", said))


def _mg(t: Target) -> float:
    return in_mg("", str(t.amount), t.unit) or 0


def _choose(
    key: str, gap_mg: float | None, most_mg: float | None, others: set[str],
    eaten: dict[str, float],     r: PlanRequest, person: finder.Person,
) -> tuple[int, int, str, Supplement, float] | None:  # fmt: skip
    """The product whose serving is nearest to the gap, then the cheapest. It may hold only this
    nutrient and others that also leave a gap. Returns how far off it is, what a month costs, the
    product and its amount in mg."""
    listings, rows = get_products(), []
    for p in finder.pick([key], person, limit=10_000):
        item = listings.get(p.sku)
        mg = _holds(p, key)
        if not {*p.guide} <= {key, *others} or not mg or (most_mg and mg > most_mg):
            continue
        if any(eaten.get(k, 0) and _over_with_food(k, eaten[k], p) for k in p.guide):
            continue
        # A label can list a compound we'd miss, such as HMB in "calcium HMB". The name tells.
        if key != "omega3" and len(p.ingredients) > 1 and key not in nutrients_in(p.title):
            continue
        if item is None or item.blocked or not item.servings:
            continue
        if not _vegan_ok(p, r.diet):
            continue
        month = math.ceil(30 * p.price_cents / item.servings)
        # Within a factor of 1.25 counts as the same, so price decides between near equals.
        off = round(abs(math.log(mg / gap_mg)) / math.log(1.25)) if gap_mg else 0
        off -= 2 * (len({*p.guide}) - 1)  # one product for two gaps is better than two
        rows.append((off, month, p.sku, p, mg))
    return min(rows, key=lambda x: x[:3], default=None)


def _gaps(
    r: PlanRequest, watch: list[Watch], targets: dict[str, Target],
    share: dict[str, float], share_fish: dict[str, float], person: finder.Person,
) -> tuple[list[Option], list[str], list[str]]:  # fmt: skip
    options: list[Option] = []
    left, ask = [], []
    budget = None if r.monthly_budget is None else round(r.monthly_budget * 100)
    gaps = {w.key: w for w in watch if w.short
            and (share.get(w.key, 0) < ENOUGH if w.key in targets else w.key == "omega3")
            }  # fmt: skip
    done: set[str] = set()
    eaten = {k: max(share.get(k, 0), share_fish.get(k, 0)) * _mg(t) for k, t in targets.items()}
    for w in gaps.values():
        covered = share.get(w.key, 0)
        if w.key in done:
            continue
        if w.key in NOT_BY_US:
            ask.append(NOT_BY_US[w.key])
            continue
        if person.unknown:
            left.append(f"{w.name}: I can't check {', '.join(person.unknown)} against it.")
            continue
        gap = most = None
        if w.key in targets:
            t = targets[w.key]
            need = _mg(t)
            gap = need * max(0.25, 1 - covered)
            if get_guide().limited(w.name):
                most = need * MOST_TIMES
        elif w.key == "omega3" and share_fish:
            continue  # the two fish days are the answer for someone who eats fish
        others = {*gaps} - done - {w.key, *NOT_BY_US}
        found = _choose(w.key, gap, most, others, eaten, r, person)
        if found is None:
            # Say so when it's this person's medicine or condition that rules the products out.
            anyone = finder.Person(allergies=person.allergies)
            held = _choose(w.key, gap, most, others, eaten, r, anyone) is not None
            left.append(
                f"{w.name}: held back because our safety lists name it with something you told me. "
                "You may still need it, so ask your doctor or pharmacist." if held else
                f"{w.name}: no product here fits the gap and passes every check. See the foods "
                "above, or ask a pharmacist."
            )  # fmt: skip
            continue
        _, month, sku, p, _ = found
        if budget is not None and sum(o.monthly_cents for o in options) + month > budget:
            left.append(f"{w.name}: over the budget (${month / 100:.2f} a month).")
            continue
        if check_together([*(o.sku for o in options), sku], r.about_me).verdict == "stop":
            left.append(f"{w.name}: not safe together with the others.")
            continue
        done |= {*p.guide}
        also = [gaps[k].name for k in p.guide if k in gaps and k != w.key]
        offer = finder._offer(p, get_guide())
        options.append(
            Option(sku=sku, title=p.title, nutrient=" and ".join([w.name, *also]),
                   amount=", ".join(i.text for i in p.ingredients),
                   directions=p.suggested_use, price=p.price, monthly_cents=month,
                   product_url=p.product_url, label_warning=p.precautions,
                   california_warning=p.store_warning, ask_first_if=offer.ask_first_if)
        )  # fmt: skip
    if options:
        found = check_together([o.sku for o in options], r.about_me)
        ask += [x.text for x in found.problems]
    return options, left, ask


# ---- 6. Ask ----------------------------------------------------------------------------------


def _ask(person: finder.Person, options: list[Option]) -> list[str]:
    guide, out = get_guide(), []
    if "blood_thinner" in person.flags:
        entry = guide.ingredients["vitamin_k"]
        quote = finder.warning(entry, "blood_thinner", guide)
        out.append(
            f'Blood thinner: keep vitamin K foods about the same from week to week. NIH: "{quote}"'
        )
    for flag in ("diabetes", "heart", "blood_pressure", "thyroid", "surgery", "birth_control"):
        if flag in person.flags:
            out.append(f"Someone who {guide.people[flag].name} should show this plan to a doctor "
                       "or dietitian first.")  # fmt: skip
    if person.unknown:
        out.append(f"Ask a pharmacist about {', '.join(person.unknown)}. I don't know it.")
    if options and not person.told:
        out.append(finder.ASK_FIRST)
    return out


# ---- In words --------------------------------------------------------------------------------


def _watched(rows: list[Watch]) -> list[str]:
    """One line for each nutrient. A quote that covers several is printed once."""
    out, seen = [], set()
    for w in rows:
        quote = (
            f"(page {w.page}, quoted above)" if w.quote in seen else f'"{w.quote}" (page {w.page})'
        )
        seen.add(w.quote)
        line = f"- **{w.name}**{f', {w.amount} a day' if w.amount else ''}. {w.why}. {quote}"
        if w.foods:
            line += f" Foods: {', '.join(w.foods)}."
        elif w.where:
            line += f' On foods: "{w.where}"'
        out.append(line)
    return out


UNBRACKET = str.maketrans("[]", "  ")  # brackets in a title would break its link


def as_markdown(plan: Plan) -> str:
    """The plan as Markdown, for the staff app and the examples."""
    if plan.status != "ok":
        return plan.text
    lines = [f"**{plan.who}.** {plan.text}"]
    if plan.watch:
        lines += ["#### What to watch", "\n".join(_watched(plan.watch))]
    for title, day in (("A sample day", plan.day), ("A sample day with fish", plan.fish_day)):
        if day:
            lines += [f"#### {title}", "\n".join(f"- {s.food}, {s.serving}" for s in day)]
    fish = bool(plan.fish_day)
    lines.append(
        f"#### What the sample day{'s' if plan.fish_day else ''} give{'' if plan.fish_day else 's'}"
    )
    head = "| Nutrient | Daily amount | Without fish |" + (" With fish |" if fish else "")
    rows = [f"| {c.nutrient} | {c.amount} | {c.share}% |"
            + (f" {c.share_fish}% |" if fish else "") for c in plan.cover]  # fmt: skip
    lines.append("\n".join([head, "|---|---|---|" + ("---|" if fish else ""), *rows]))
    if plan.low:
        lines.append(
            f"{'Both days give' if plan.fish_day else 'This day gives'} less than half of these. "
            "Foods that add more:"
        )
        lines.append("\n".join(f"- {x}" for x in plan.low))
    if plan.tips:
        lines += ["#### Eat them together, or apart", "\n".join(f"- {t}" for t in plan.tips)]
    if plan.options:
        lines += [
            f"#### Supplements that could fill a gap, {plan.monthly_cost} a month",
            "\n".join(
                f"- **{o.nutrient}**: [{o.title.translate(UNBRACKET)}]({o.product_url}) "
                f"({o.sku}), {o.amount} a serving, {o.price}, ${o.monthly_cents / 100:.2f} a month."
                + (f" California: {o.california_warning}" if o.california_warning else "")
                for o in plan.options
            ),
        ]
    if plan.left_out:
        lines += ["#### Left out", "\n".join(f"- {x}" for x in plan.left_out)]
    if plan.ask:
        lines += ["#### Ask first", "\n".join(f"- {x}" for x in plan.ask)]
    return "\n\n".join([*lines, f"_{plan.notice}_"])


EXAMPLES: dict[str, PlanRequest] = {
    "A vegan woman of 32": PlanRequest(age=32, sex="woman", diet="vegan"),
    "A man of 45 who eats everything": PlanRequest(age=45, sex="man"),
    "A woman of 68 who wants to look after her bones": PlanRequest(
        age=68, sex="woman", goals=["bones"]
    ),
    "A man of 74 on warfarin": PlanRequest(age=74, sex="man", about_me="I take warfarin"),
    "A vegetarian woman of 27 who trains hard": PlanRequest(
        age=27, sex="woman", diet="vegetarian", goals=["training"]
    ),
    "A woman of 41 with a milk and nut allergy": PlanRequest(
        age=41, sex="woman", about_me="I am allergic to milk and nuts"
    ),
    "A man of 29 on the night shift, $5 a month": PlanRequest(
        age=29, sex="man", about_me="I work the night shift", monthly_budget=5
    ),
    "A man of 60 with kidney disease": PlanRequest(
        age=60, sex="man", about_me="I have kidney disease"
    ),
}


def examples() -> str:
    parts = [
        "# Example nutrition plans",
        "Made by `python -m src.supplements.plans --examples docs/nutrition-plans.md`. Every "
        "person here is made up. See [supplements.md](supplements.md) for how a plan is built.",
    ]
    for title, request in EXAMPLES.items():
        body = as_markdown(make(request)).replace("\n#### ", "\n### ")
        parts += [f"## {title}", re.sub(r"\n\n_General information.*_$", "", body, flags=re.S)]
    notice = Plan(status="ok", text="").notice
    return "\n\n".join([*parts, "## About every plan", notice]) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--examples", type=Path)
    parser.add_argument("--age", type=int, default=40)
    parser.add_argument("--sex", choices=["man", "woman"], default="woman")
    parser.add_argument(
        "--diet", choices=["everything", "vegetarian", "vegan"], default="everything"
    )
    parser.add_argument("--goal", action="append", default=[])
    parser.add_argument("--about-me", default="")
    parser.add_argument("--budget", type=float)
    a = parser.parse_args()
    if a.examples:
        a.examples.write_text(examples(), encoding="utf-8", newline="\n")
        return
    print(as_markdown(make(PlanRequest(age=a.age, sex=a.sex, diet=a.diet, goals=a.goal,
                                       about_me=a.about_me, monthly_budget=a.budget))))  # fmt: skip


if __name__ == "__main__":
    main()
