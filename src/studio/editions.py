"""A California catalog edition for one audience: select, write, render, then criticize.

Code picks every item from stated preferences and explains why. A writer supplies only the
headline and opening. The critic reads the finished page and checks it against the source data.
"""

from __future__ import annotations

import html
import re
from collections import defaultdict
from collections.abc import Callable
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from typing import Literal
from xml.sax.saxutils import escape

import yaml
from pydantic import BaseModel, ConfigDict, Field
from reportlab.graphics.shapes import Drawing, Line, Polygon
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import (
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from src import tracing
from src.catalog.models import Product, format_cents
from src.catalog.store import Catalog
from src.safety import california, faa, guard
from src.safety.registry import Contents, Registry
from src.safety.schemas import CriticVerdict, MemberProfile
from src.sales.grounding import price_errors
from src.studio.agents import PALETTE
from src.studio.auditor import load_rules, reading_grade
from src.studio.care_card import CardCopy
from src.studio.renderer import MATERIAL_ID_PENDING, _env, data_uri, disclaimers

MAX_ROUNDS = 3
STATEMENTS = (
    "This edition is for adults. Follow the Drug Facts label on each package. If this page and the "
    "label differ, the label is right.",
    "This page is not medical advice. Ask your doctor or pharmacist before you use a new medicine, "
    "above all if you are pregnant, take other medicines or have a health condition.",
    "The booklet does not list inactive ingredients such as dyes, sugar or gluten. Check "
    "the label.",
    "Items were chosen by fixed rules for a group of people, not from anyone's health records.",
)
UNKNOWN_FORMULA = ("unknown", "uncertain")


class UnknownPreferenceError(ValueError):
    """The audience asks to avoid something our sources can't check."""


class Audience(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=3, max_length=60)
    needs: list[str] = Field(min_length=1, max_length=5)
    avoid: list[str] = Field(default_factory=list, max_length=10)
    non_drowsy: bool = False
    pilots: bool = False
    max_price: float | None = Field(default=None, gt=0, le=500)
    picks_per_need: int = Field(default=2, ge=1, le=3)


class Alternative(BaseModel):
    kind: Literal["Same active ingredient", "Different active ingredient", "No medicine"]
    item_number: str
    name: str
    price: str
    ingredients: str
    flying: str = ""
    warning: str = ""  # Proposition 65
    notices: list[str] = Field(default_factory=list)


class Pick(BaseModel):
    item_number: str
    name: str
    size: str
    price: str
    page: int
    ingredients: list[str]  # with the FDA code when we have it
    ingredient_source: str
    reasons: list[str]
    flying: str = ""
    warning: str = ""  # Proposition 65
    notices: list[str] = Field(default_factory=list)
    alternatives: list[Alternative] = Field(default_factory=list)


class Section(BaseModel):
    need: str
    picks: list[Pick]


class LeftOut(BaseModel):
    item_number: str
    name: str
    reasons: list[str]


class Edition(BaseModel):
    audience: Audience
    copy_text: CardCopy
    sections: list[Section]
    combine: list[str]
    left_out: list[LeftOut]
    empty_needs: list[str]


@lru_cache(maxsize=1)
def config() -> dict:
    return yaml.safe_load(Path(__file__).with_name("audiences.yaml").read_text(encoding="utf-8"))


def _avoid_profile(audience: Audience, registry: Registry) -> MemberProfile:
    names: list[str] = []
    classes: list[str] = []
    for text in audience.avoid:
        found, unknown = registry.read_list(text)
        groups = registry.find_classes(text)
        if unknown or not (found or groups):
            raise UnknownPreferenceError(
                f'We can\'t check for "{", ".join(unknown) or text}". Our sources cover active '
                "ingredients only."
            )
        names += found
        classes += groups
    return MemberProfile(allergies=names, allergy_classes=classes, is_pilot=audience.pilots)


def _problems(
    p: Product, contents: Contents, audience: Audience, profile: MemberProfile, registry: Registry
) -> list[str]:
    """Why an item doesn't suit this audience. Empty means it can be shown."""
    out = []
    avoids = bool(profile.allergies or profile.allergy_classes)
    if avoids and guard.allergy({p.item_number: 1}, profile, registry).findings:
        out.append("Contains, or is closely related to, something this audience avoids")
    if contents.basis in UNKNOWN_FORMULA and (avoids or audience.non_drowsy or audience.pilots):
        out.append("We can't confirm its formula")
    if audience.non_drowsy and any("sedating" in i.classes for i in contents.ingredients):
        out.append("Has an ingredient that can cause drowsiness")
    if audience.pilots:
        fly = faa.check_contents(contents)
        if fly.faa_status == "NO_GO":
            out.append("NO GO in the FAA guide")
        elif fly.clearance_required:
            out.append("The FAA guide doesn't clear it, so a pilot must ask an AME")
    if audience.max_price is not None and p.price_cents > round(audience.max_price * 100):
        out.append(f"Costs more than {format_cents(round(audience.max_price * 100))}")
    return out


def _family(p: Product, contents: Contents) -> tuple[str, ...]:
    """Items that are the same thing for a shopper: same active ingredients or same kind."""
    if contents.ingredients:
        return tuple(sorted({i.base for i in contents.ingredients}))
    return ("adhesive bandage",) if re.search("band|nexcare", p.name, re.I) else (p.name,)


def _flying(contents: Contents, profile: MemberProfile) -> str:
    if not profile.is_pilot or contents.basis == "none":
        return ""
    return faa.check_contents(contents).rationale


def _shared(p: Product, q: Product, registry: Registry) -> set[str]:
    """Active ingredients two items have in common."""
    a, b = (registry.contents(x.item_number).ingredients for x in (p, q))
    return {i.base for i in a} & {i.base for i in b}


def _reasons(
    p: Product, contents: Contents, audience: Audience, profile: MemberProfile
) -> list[str]:
    out = []
    if contents.basis == "printed":
        out.append("The booklet prints its active ingredient")
    if contents.basis == "none":
        out.append("It isn't a medicine")
    elif profile.allergies or profile.allergy_classes:
        out.append(f"No active ingredient matches: {', '.join(audience.avoid)}")
    if audience.non_drowsy and contents.ingredients:
        out.append("No active ingredient we know to cause drowsiness")
    if audience.max_price is not None:
        out.append(f"Within {format_cents(round(audience.max_price * 100))}")
    return out


def _ingredient_lines(contents: Contents) -> list[str]:
    if not contents.ingredients:
        return [contents.text]
    prefix = "May contain " if contents.basis == "uncertain" else ""
    return [
        f"{prefix}{i.name} (FDA code {i.unii})" if i.unii else f"{prefix}{i.name}"
        for i in contents.ingredients
    ]


def _source(contents: Contents) -> str:
    return {
        "printed": "Printed in the booklet.",
        "none": "",
        "inferred": "Worked out from the product name and strength. Check the label.",
    }.get(contents.basis, "Not confirmed. Check the label.")


def _alternative(kind: str, p: Product, profile: MemberProfile, registry: Registry) -> Alternative:
    contents = registry.contents(p.item_number)
    fly = _flying(contents, profile)
    return Alternative(
        kind=kind,
        item_number=p.item_number,
        name=p.name,
        price=p.price,
        ingredients=contents.text,
        flying=fly,
        warning=california.warning_text(contents),
        notices=california.notices(contents),
    )


def build_edition(audience: Audience, registry: Registry, copy_text: CardCopy) -> Edition:
    catalog, needs = registry.catalog, config()["needs"]
    if unknown := [n for n in audience.needs if n not in needs]:
        raise UnknownPreferenceError(f"Not a topic we cover: {', '.join(unknown)}")
    profile = _avoid_profile(audience, registry)
    sections, left_out, empty = [], {}, []
    featured: set[str] = set()

    for key in dict.fromkeys(audience.needs):
        need, suitable = needs[key], []
        for p in catalog.products:
            contents = registry.contents(p.item_number)
            if (
                p.category not in need["sections"]
                or (need.get("skip") and re.search(need["skip"], p.name, re.I))
                or (need.get("only") and not re.search(need["only"], p.name, re.I))
                or (need["medicine"] and contents.basis == "none")
            ):
                continue
            if problems := _problems(p, contents, audience, profile, registry):
                left_out[p.item_number] = LeftOut(
                    item_number=p.item_number, name=p.name, reasons=problems
                )
            else:
                suitable.append(p)
        # Items without a California warning first, then a printed formula, then fewer active
        # ingredients, then price.
        suitable.sort(
            key=lambda p: (
                bool(california.warning_text(c := registry.contents(p.item_number))),
                california.adults_only(c),
                c.basis not in ("printed", "none"),
                len(c.ingredients),
                p.price_cents,
                p.item_number,
            )
        )
        families: dict[tuple[str, ...], list[Product]] = defaultdict(list)
        for p in suitable:
            families[_family(p, registry.contents(p.item_number))].append(p)
        groups = [g for g in families.values() if g[0].item_number not in featured]
        chosen = groups[: audience.picks_per_need]
        if not chosen:
            empty.append(need["label"])
            continue
        picks = []
        for group in chosen:
            p, contents = group[0], registry.contents(group[0].item_number)
            featured.add(p.item_number)
            options = []
            if len(group) > 1:
                same = "Same active ingredient" if contents.ingredients else "No medicine"
                options.append(_alternative(same, group[1], profile, registry))
            others = [
                g
                for g in [*groups[audience.picks_per_need :], *chosen]
                if g is not group and not _shared(p, g[0], registry)
            ]
            if others:
                other = others[0][0]
                has = registry.contents(other.item_number).ingredients
                kind = "Different active ingredient" if has else "No medicine"
                options.append(_alternative(kind, other, profile, registry))
            for number in need.get("no_medicine", ()):
                q = catalog.get(number)
                if (
                    q
                    and number != p.item_number
                    and not _problems(q, registry.contents(number), audience, profile, registry)
                ):
                    if not registry.contents(number).ingredients:
                        options.append(_alternative("No medicine", q, profile, registry))
                        break
            picks.append(
                Pick(
                    item_number=p.item_number,
                    name=p.name + ("*" if p.part_b_d else "") + (" ‡" if p.dual_purpose else ""),
                    size=", ".join(s for s in (p.strength, p.packaging) if s),
                    price=p.price,
                    page=p.page,
                    ingredients=_ingredient_lines(contents),
                    ingredient_source=_source(contents),
                    reasons=_reasons(p, contents, audience, profile),
                    flying=_flying(contents, profile),
                    warning=california.warning_text(contents),
                    notices=california.notices(contents),
                    alternatives=options,
                )
            )
        sections.append(Section(need=need["label"], picks=picks))
    if not sections:
        raise UnknownPreferenceError(
            "No catalog item meets every preference. Loosen the price limit or the items to avoid."
        )
    return Edition(
        audience=audience,
        copy_text=copy_text,
        sections=sections,
        combine=_combine(sections, registry),
        left_out=list(left_out.values()),
        empty_needs=empty,
    )


def _combine(sections: list[Section], registry: Registry) -> list[str]:
    """Items on this page that must not be used together."""
    return _combine_numbers(
        [n for s in sections for p in s.picks
         for n in (p.item_number, *(a.item_number for a in p.alternatives))],
        registry,
    )  # fmt: skip


def _combine_numbers(numbers: list[str], registry: Registry) -> list[str]:
    shown = dict.fromkeys(numbers)
    same: dict[str, list[str]] = defaultdict(list)
    nsaids = []
    for number in shown:
        ingredients = registry.contents(number).ingredients
        for base in dict.fromkeys(i.base for i in ingredients):
            same[base].append(number)
        if any("nsaid" in i.classes for i in ingredients):
            nsaids.append(number)
    out = [
        f"Items {', '.join(numbers)} all contain {base}. Use only one of them at a time "
        "unless your doctor or pharmacist says otherwise."
        for base, numbers in same.items()
        if len(numbers) > 1
    ]
    if len(nsaids) > 1:
        out.append(
            f"Items {', '.join(nsaids)} are all NSAID pain relievers. Do not combine them unless "
            "your doctor tells you to."
        )
    return out


def template_writer(audience: Audience, notes: str | None) -> CardCopy:
    opening = "Each item shows its active ingredients, its price and what to check first."
    if audience.pilots:
        opening += " Read the flying note before you fly."
    return CardCopy(headline=f"OTC picks for {audience.name.lower()}", opening=opening)


Writer = Callable[[Audience, str | None], CardCopy]


def render_html(edition: Edition, registry: Registry) -> str:
    return _env.get_template("edition.html.j2").render(
        e=edition,
        palette=PALETTE,
        image=data_uri,
        brand=registry.catalog.data.brand,
        year=registry.catalog.data.plan_year,
        statements=STATEMENTS,
        fly_source=faa.SOURCE if edition.audience.pilots else "",
        legal=disclaimers(registry.catalog),
        material_line=MATERIAL_ID_PENDING,
    )


# --- Critic -------------------------------------------------------------------------------


def _text(page: str) -> str:
    page = re.sub(r"<(style|svg)[\s\S]*?</\1>|<[^>]+>", " ", page)
    return re.sub(r"\s+", " ", html.unescape(page)).strip()


def _expected_item(
    number: str, audience: Audience, profile: MemberProfile, registry: Registry
) -> str:
    """The exact text of one item's box, written from the source data without the template."""
    p, c = registry.catalog.get(number), registry.contents(number)
    size = ", ".join(s for s in (p.strength, p.packaging) if s)
    parts = [
        p.name + ("*" if p.part_b_d else "") + (" ‡" if p.dual_purpose else ""),
        f"{size}." if size else "",
        f"Item {number}, booklet page {p.page}",
        p.price,
        "Active ingredients",
        *_ingredient_lines(c),
        _source(c),
    ]
    if reasons := _reasons(p, c, audience, profile):
        parts.append(f"Why it's here: {'. '.join(reasons)}.")
    if fly := _flying(c, profile):
        parts.append(f"Flying: {fly}")
    return " ".join([*parts, *_expected_warnings(c)])


def _expected_warnings(c: Contents) -> list[str]:
    warning = california.warning_text(c)
    return [*([f"WARNING: {warning}"] if warning else []), *california.notices(c)]


def _expected_alternative(
    kind: str, number: str, profile: MemberProfile, registry: Registry
) -> str:
    p, c = registry.catalog.get(number), registry.contents(number)
    active = "" if kind == "No medicine" else "Active: "
    parts = [f"{kind}: {p.name}, {p.price}. Item {number}. {active}{c.text}."]
    if fly := _flying(c, profile):
        parts.append(f"Flying: {fly}")
    return " ".join([*parts, *_expected_warnings(c)])


def _kind_is_true(kind: str, mine: Contents, theirs: Contents) -> bool:
    a, b = ({i.base for i in c.ingredients} for c in (mine, theirs))
    return {
        "Same active ingredient": bool(a) and a == b,
        "Different active ingredient": bool(b) and not a & b,
        "No medicine": not b,
    }.get(kind, False)


def _same(expected: str, found: str) -> bool:
    return re.sub(r"\s+", " ", expected).strip() == found


def review(page: str, audience: Audience, registry: Registry, copy_text: CardCopy) -> CriticVerdict:
    """Check the finished page, item by item, against the booklet and the rule files."""
    grounding, missing, wording = [], [], []
    profile = _avoid_profile(audience, registry)
    blocks = re.findall(r'<article data-item="(\w+)"[^>]*>([\s\S]*?)</article>', page)
    alternatives = re.findall(r'<li data-alternative="(\w+)"[^>]*>([\s\S]*?)</li>', page)
    if not blocks:
        grounding.append("The page has no items.")
    # An alternative's warning must not count as the warning of the item above it.
    blocks = [(n, block.split('<ul class="alt">')[0]) for n, block in blocks]
    for number, block in [*blocks, *alternatives]:
        product, body = registry.catalog.get(number), _text(block)
        if product is None:
            grounding.append(f"Item {number} is not in the catalog.")
            continue
        contents = registry.contents(number)
        for fact in (product.name, product.price, f"Item {number}"):
            if fact not in body:
                grounding.append(f'Item {number} must show "{fact}".')
        # Look in the ingredient panel itself: the product's name may contain the same word.
        panel = re.search(r'<div class="active">([\s\S]*?)</div>', block)
        listed = _text(panel[1]) if panel else body.partition("Active:")[2] or body
        for name in contents.names or [contents.text]:
            if name.lower() not in listed.lower():
                grounding.append(f"Item {number} must name its active ingredient, {name}.")
        # Each warning has to be in the item's own box (27 CCR 25602(c)).
        warning = california.warning_text(contents)
        if warning and f"WARNING: {warning}" not in body:
            missing.append(f"Item {number} is missing its Proposition 65 warning.")
        if not warning and "P65Warnings" in body:
            grounding.append(f"Item {number} has a Proposition 65 warning it doesn't need.")
        for notice in california.notices(contents):
            if notice not in body:
                missing.append(f'Item {number} is missing: "{notice}"')
        for problem in _problems(product, contents, audience, profile, registry):
            grounding.append(f"Item {number} doesn't suit this audience: {problem}.")
        if (fly := _flying(contents, profile)) and fly not in body:
            missing.append(f"Item {number} is missing its flying rule.")
    known = registry.catalog.get
    for number, block in blocks:
        body = _text(block).removesuffix("Alternatives").strip()
        if known(number) and not _same(_expected_item(number, audience, profile, registry), body):
            grounding.append(f"Item {number} doesn't match the source data word for word.")
    numbers_shown: list[str] = []
    for number, article in re.findall(
        r'<article data-item="(\w+)"[^>]*>([\s\S]*?)</article>', page
    ):
        numbers_shown.append(number)
        for other, block in re.findall(
            r'<li data-alternative="(\w+)"[^>]*>([\s\S]*?)</li>', article
        ):
            numbers_shown.append(other)
            if not (known(number) and known(other)):
                continue
            body = _text(block)
            kind = body.partition(":")[0]
            if not _kind_is_true(kind, registry.contents(number), registry.contents(other)):
                grounding.append(f'Item {other} is wrongly labeled "{kind}" for item {number}.')
            if not _same(_expected_alternative(kind, other, profile, registry), body):
                grounding.append(f"Alternative {other} doesn't match the source data.")
        # "Different active ingredient" must be true, or it invites a double dose.
        for other in re.findall(
            r'<li data-alternative="(\w+)"[^>]*><strong>Different active', article
        ):
            p, q = registry.catalog.get(number), registry.catalog.get(other)
            if p and q and (shared := _shared(p, q, registry)):
                grounding.append(
                    f"Item {other} is not a different ingredient from item {number}: both "
                    f"contain {', '.join(sorted(shared))}."
                )
    text = _text(page)
    grounding += price_errors(text, registry.catalog)
    if all(map(known, numbers_shown)):
        box = re.search(r'<section class="combine">([\s\S]*?)</section>', page)
        lines = [_text(x) for x in re.findall(r"<p>([\s\S]*?)</p>", box[1])] if box else []
        if lines != _combine_numbers(numbers_shown, registry):
            missing.append('The "Do not combine" list is missing or wrong.')
    required = [*STATEMENTS, *disclaimers(registry.catalog), MATERIAL_ID_PENDING]
    missing += [
        f'Required text is missing: "{t[:60]}".'
        for t in required
        if re.sub(r"\s+", " ", t).strip() not in text
    ]
    written = f"{copy_text.headline}. {copy_text.opening}"
    if html.unescape(copy_text.headline) not in text:
        grounding.append("The headline on the page is not the one that was written.")
    own_words = written.replace(audience.name, "").replace(audience.name.lower(), "")
    if numbers := re.findall(r"\$?\d[\d.,]*", own_words):
        grounding.append(f"The opening must not state numbers ({', '.join(numbers)}).")
    if re.search(r"\b(?:safe|cleared|approved)\b", written, re.I):
        grounding.append("The opening must not say that anything is safe, cleared or approved.")
    for rule in load_rules()["prohibited"]:
        if found := re.search(rule["pattern"], written, re.I):
            wording.append(f'"{found[0]}": {rule["reason"]} {rule["fix"]}')
    if reading_grade(written) > load_rules()["max_reading_grade"]:
        wording.append("Use shorter sentences and simpler words.")
    problems = grounding + missing + wording
    return CriticVerdict(
        status="NEEDS_REVISION" if problems else "APPROVED",
        grounding_ok=not grounding,
        regulatory_disclaimers_present=not missing,
        brand_tone_score=max(1, 10 - 4 * len(wording)),
        revision_notes="\n".join(problems) or None,
    )


class EditionResult(BaseModel):
    edition: Edition
    html: str
    history: list[CriticVerdict]

    @property
    def approved(self) -> bool:
        return self.history[-1].status == "APPROVED"


def create_edition(
    audience: Audience, registry: Registry, writer: Writer = template_writer
) -> EditionResult:
    """Write, render and review, up to three rounds. Only show the page if ``approved``."""
    notes: str | None = None
    history: list[CriticVerdict] = []
    for _ in range(MAX_ROUNDS):
        with tracing.span("writer", "agent", {"notes": notes}):
            copy_text = writer(audience, notes)
        edition = build_edition(audience, registry, copy_text)
        page = render_html(edition, registry)
        with tracing.span("critic", "agent") as step:
            step.output = verdict = review(page, audience, registry, copy_text)
        history.append(verdict)
        if history[-1].status == "APPROVED":
            break
        notes = history[-1].revision_notes
    return EditionResult(edition=edition, html=page, history=history)


def _warning_box(text: str, style: ParagraphStyle) -> Table:
    """The Proposition 65 symbol to the left of its text, as 27 CCR 25603(a)(1) requires."""
    symbol = Drawing(26, 24)
    black = colors.black
    symbol.add(
        Polygon([13, 22, 24.5, 2, 1.5, 2], fillColor=colors.HexColor("#FFD800"),
                strokeColor=black, strokeWidth=2.2)
    )  # fmt: skip
    symbol.add(Line(13, 16, 13, 9, strokeColor=black, strokeWidth=2.2))
    symbol.add(Line(13, 6.8, 13, 4.8, strokeColor=black, strokeWidth=2.2))
    box = Table([[symbol, Paragraph(f"<b>WARNING:</b> {text}", style)]], colWidths=[36, 400])
    box.setStyle(
        TableStyle([("BOX", (0, 0), (-1, -1), 1.2, black), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")])
    )
    return box


def edition_pdf(edition: Edition, catalog: Catalog) -> bytes:
    base = getSampleStyleSheet()
    body = ParagraphStyle("b", parent=base["BodyText"], fontSize=11, leading=15)
    small = ParagraphStyle("s", parent=base["BodyText"], fontSize=9, leading=12)
    head = ParagraphStyle(
        "h", parent=base["Heading2"], textColor=colors.HexColor(PALETTE["primary"]), fontSize=16
    )

    def text(value: str) -> str:
        return escape(value.replace("”", '"').replace("’", "'").replace("‡", "(DP)"))

    story: list = [
        Paragraph(text(edition.copy_text.headline), base["Title"]),
        Paragraph(text(edition.copy_text.opening), body),
    ]
    for section in edition.sections:
        story.append(Paragraph(text(section.need), head))
        for p in section.picks:
            rows = [
                f"<b>{text(p.name)}</b> - <b>{p.price}</b>",
                text(f"Item {p.item_number}, {p.size}, booklet page {p.page}"),
                f"<b>Active ingredients:</b> {text('; '.join(p.ingredients))}. "
                f"{text(p.ingredient_source)}",
            ]
            if p.reasons:
                rows.append(f"<b>Why it is here:</b> {text('. '.join(p.reasons))}.")
            if p.flying:
                rows.append(f"<b>Flying:</b> {text(p.flying)}")
            block = [Paragraph(r, body) for r in rows]
            if p.warning:
                block.append(_warning_box(text(p.warning), body))
            block += [Paragraph(f"<b>{text(n)}</b>", body) for n in p.notices]
            for a in p.alternatives:
                extra = f" Flying: {a.flying}" if a.flying else ""
                extra += "".join(f" {n}" for n in a.notices)
                line = f"{a.name}, item {a.item_number}, {a.price}. {a.ingredients}.{extra}"
                block.append(Paragraph(f"<b>Or: {a.kind.lower()}.</b> {text(line)}", body))
                if a.warning:
                    block.append(_warning_box(text(a.warning), body))
            story += [KeepTogether(block), Spacer(1, 12)]
    if edition.combine:
        story.append(Paragraph("Do not combine", head))
        story += [Paragraph(text(c), body) for c in edition.combine]
    story += [Spacer(1, 12), *(Paragraph(text(s), body) for s in STATEMENTS)]
    story += [Paragraph(text(s), small) for s in disclaimers(catalog)]
    story.append(Paragraph(MATERIAL_ID_PENDING, small))
    buf = BytesIO()
    SimpleDocTemplate(buf, pagesize=letter, title=edition.copy_text.headline).build(story)
    return buf.getvalue()
