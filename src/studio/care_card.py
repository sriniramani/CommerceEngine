"""Member Care & Protocol Card: a writer, a designer and a strict critic, up to 3 rounds.

Every fact on the card is computed from the catalog and the safety checks. The writer only supplies
the headline and opening line, so an optional AI writer can't change a wait time or a price.
"""

from __future__ import annotations

import html
import re
from collections.abc import Callable
from io import BytesIO
from xml.sax.saxutils import escape

from pydantic import BaseModel, Field
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from src import tracing
from src.catalog.models import format_cents
from src.catalog.store import get_catalog
from src.safety import faa, guard, insurance
from src.safety.registry import Registry, get_registry
from src.safety.schemas import (
    CriticVerdict,
    MemberProfile,
    PilotFitnessResult,
    SafetyCheckResult,
)
from src.sales.grounding import price_errors
from src.studio.agents import PALETTE
from src.studio.auditor import load_rules, reading_grade
from src.studio.renderer import _env

MAX_ROUNDS = 3
REQUIRED = (
    "Follow the Drug Facts label",
    "not a substitute for professional medical advice",
)
NOT_SENT = "This list has not been sent. You still need to place the order."
FAA_LABELS = {
    "GO": "Generally safe to fly",
    "CONDITIONAL_GROUND_TRIAL": "Ground trial first",
    "NO_GO": "DO NOT FLY",
    "N/A": "",
}
ASK_AME = "Ask your AME first"


def fly_label(result: PilotFitnessResult) -> str:
    """The short label. It must never sound milder than the rule beside it."""
    if result.clearance_required and result.faa_status != "NO_GO":
        return ASK_AME
    return FAA_LABELS[result.faa_status]


class CardCopy(BaseModel):
    headline: str
    opening: str


class CardItem(BaseModel):
    item_number: str
    name: str
    size: str
    quantity: int
    price: str
    line_total: str
    ingredients: str
    marks: str
    faa_status: str = "N/A"
    faa_label: str = ""
    faa_text: str = ""


class CareCard(BaseModel):
    copy_text: CardCopy
    items: list[CardItem]
    total: str
    allergy_badge: str
    allergy_cleared: bool
    faa_badge: str
    faa_text: str
    reminders: list[str]
    benefit: list[str]
    legal: list[str]
    plan_name: str


REQUIRED_TEXT = (
    "Follow the Drug Facts label on each package for how much to use and how often. If this card "
    "and the label differ, the label is right.",
    "This card is for information only and is not a substitute for professional medical advice. "
    "Ask your doctor or pharmacist about your own situation.",
)


def template_writer(card_facts: dict, notes: str | None) -> CardCopy:
    opening = "Keep this card with your medicines. It lists what you chose and what to check first."
    if card_facts["is_pilot"]:
        opening += " Read the flying section before you fly."
    return CardCopy(headline="Your care card", opening=opening)


Writer = Callable[[dict, str | None], CardCopy]


def _allergy_badge(profile: MemberProfile, safety: SafetyCheckResult) -> tuple[str, bool]:
    if profile.allergies is None:
        return "Allergies not checked", False
    if safety.allergy_conflicts:
        return "Allergy warning: do not use", False
    if safety.unverified_items:
        return "Allergy check incomplete: read the labels", False
    if not (profile.allergies or profile.allergy_classes):
        return "You told us you have no allergies", True
    told = [*profile.allergies, *(c.upper() for c in profile.allergy_classes)]
    # Words our sources don't cover were never checked, so the card must not say they were.
    known = get_registry(get_catalog()).ingredients
    if unknown := [a for a in profile.allergies if a not in known]:
        return f"Not checked: {', '.join(unknown)}. Read the labels", False
    return f"No active ingredient matches: {', '.join(told)}", True


def build_card(
    cart: dict[str, int],
    profile: MemberProfile,
    registry: Registry,
    allowance_cents: int | None,
    copy_text: CardCopy,
    ordered: bool = False,
) -> CareCard:
    """Work out every fact on the card."""
    total = registry.catalog.total(cart, allowance_cents)
    safety = guard.check_cart(cart, profile, registry)
    plan = insurance.verify_for(
        cart, profile, registry, allowance_cents, safety.apap_limit_exceeded
    )
    items = []
    for ln in total.lines:
        p = ln.product
        contents = registry.contents(p.item_number)
        fly = faa.check_items([p.item_number], profile, registry)
        inferred = " (check the label)" if contents.basis == "inferred" else ""
        items.append(
            CardItem(
                item_number=p.item_number,
                name=p.name,
                size=", ".join(s for s in (p.strength, p.packaging) if s),
                quantity=ln.quantity,
                price=p.price,
                line_total=format_cents(ln.total_cents),
                ingredients=contents.text + inferred,
                marks=("*" if p.part_b_d else "") + ("‡" if p.dual_purpose else ""),
                faa_status=fly.faa_status,
                faa_label=fly_label(fly),
                faa_text=fly.rationale if fly.faa_status != "N/A" else "",
            )
        )
    badge, cleared = _allergy_badge(profile, safety)
    overall = faa.check_items(cart, profile, registry)
    benefit = [n.replace("*", "") for n in plan.notes] + plan.qll_violations
    if plan.allowance_remaining_usd is not None:
        benefit.insert(0, f"Left this quarter: ${plan.allowance_remaining_usd:.2f}")
    if plan.out_of_pocket_usd:
        benefit.insert(0, f"You pay over the allowance: ${plan.out_of_pocket_usd:.2f}")
    return CareCard(
        copy_text=copy_text,
        items=items,
        total=format_cents(total.subtotal_cents),
        allergy_badge=badge,
        allergy_cleared=cleared,
        faa_badge=fly_label(overall),
        faa_text=f"{faa.SOURCE}; {overall.regulation}. When in doubt, do not fly."
        if overall.faa_status != "N/A"
        else "",
        reminders=[w.replace("**", "") for w in safety.warnings],
        benefit=benefit,
        legal=[*REQUIRED_TEXT, *([] if ordered else [NOT_SENT])],
        plan_name="Aetna Better Health"
        if profile.plan == "Aetna_Better_Health_OTC"
        else "HealthSpring OTC benefit",
    )


def render_html(card: CareCard) -> str:
    return _env.get_template("care_card.html.j2").render(card=card, palette=PALETTE)


def _expected_top(
    cart: dict[str, int],
    profile: MemberProfile,
    registry: Registry,
    copy_text: CardCopy,
    safety: SafetyCheckResult,
) -> str:
    """The card's text down to the total, written from the source data without the template."""
    overall = faa.check_items(cart, profile, registry)
    parts = [copy_text.headline, copy_text.opening]
    parts.append(f"Allergies: {_allergy_badge(profile, safety)[0]}")
    if label := fly_label(overall):
        parts.append(f"Flying: {label}")
    total = registry.catalog.total(cart)
    for line in total.lines:
        p, contents = line.product, registry.contents(line.product.item_number)
        marks = ("*" if p.part_b_d else "") + ("‡" if p.dual_purpose else "")
        size = "".join(f", {s}" for s in (p.strength, p.packaging) if s)
        check = " (check the label)" if contents.basis == "inferred" else ""
        parts.append(f"{p.name}{marks} {line.quantity} × {p.price} Item {p.item_number}{size}")
        parts.append(f"Active ingredients: {contents.text}{check}")
        fly = faa.check_items([p.item_number], profile, registry)
        if fly.faa_status != "N/A":
            parts.append(f"{fly_label(fly)}. {fly.rationale}")
    parts.append(f"Total before tax {format_cents(total.subtotal_cents)}")
    return re.sub(r"\s+", " ", " ".join(parts)).strip()


def review(
    page: str,
    cart: dict[str, int],
    profile: MemberProfile,
    registry: Registry,
    copy_text: CardCopy,
    ordered: bool = False,
) -> CriticVerdict:
    """Strict check of the finished card against facts worked out again from the source data."""
    text = re.sub(r"<(style)[\s\S]*?</\1>|<[^>]+>", " ", page)
    text = html.unescape(re.sub(r"\s+", " ", text)).strip()
    grounding, missing, tone = [], [], 10
    for number in cart:
        product = registry.catalog.get(number)
        if f"Item {number}" not in text or (product and product.price not in text):
            grounding.append(f"Item {number} or its price is missing.")
        fly = faa.check_items([number], profile, registry)
        if fly.faa_status == "NO_GO" and ("DO NOT FLY" not in text or fly.rationale not in text):
            missing.append(f"The DO NOT FLY warning for item {number} is missing.")
    safety = guard.check_cart(cart, profile, registry)
    if not text.startswith(_expected_top(cart, profile, registry, copy_text, safety)):
        grounding.append("The badges, items or total don't match the source data word for word.")
    missing += [
        f'A safety reminder is missing: "{w[:60]}".'
        for w in safety.warnings
        if re.sub(r"\s+", " ", w.replace("**", "")).strip() not in text
    ]
    grounding += price_errors(text, registry.catalog)
    if format_cents(registry.catalog.total(cart).subtotal_cents) not in text:
        grounding.append("The order total is wrong or missing.")
    missing += [f'Required text is missing: "{t}".' for t in REQUIRED if t not in text]

    if ordered == (NOT_SENT in text):
        grounding.append("The card must say whether the order was placed, and say it correctly.")

    written = f"{copy_text.headline}. {copy_text.opening}"
    if numbers := re.findall(r"\$?\d[\d.,]*", written):
        grounding.append(f"The opening must not state numbers ({', '.join(numbers)}).")
    if re.search(r"\b(?:safe|cleared|approved)\b", written, re.I):
        grounding.append("The opening must not say that anything is safe, cleared or approved.")
    wording = []
    for rule in load_rules()["prohibited"]:
        if found := re.search(rule["pattern"], written, re.I):
            wording.append(f'"{found[0]}": {rule["reason"]} {rule["fix"]}')
    if reading_grade(written) > load_rules()["max_reading_grade"]:
        wording.append("Use shorter sentences and simpler words.")
    tone = max(1, tone - 4 * len(wording))
    problems = grounding + missing + wording
    return CriticVerdict(
        status="NEEDS_REVISION" if problems else "APPROVED",
        grounding_ok=not grounding,
        regulatory_disclaimers_present=not missing,
        brand_tone_score=tone,
        revision_notes="\n".join(problems) or None,
    )


class CardResult(BaseModel):
    card: CareCard
    html: str
    verdict: CriticVerdict
    rounds: int
    history: list[CriticVerdict] = Field(default_factory=list)


def create_card(
    cart: dict[str, int],
    profile: MemberProfile,
    registry: Registry,
    allowance_cents: int | None = None,
    writer: Writer = template_writer,
    ordered: bool = False,
) -> CardResult:
    """Write, design and review until approved. Only show the card if ``verdict`` is APPROVED."""
    notes: str | None = None
    history: list[CriticVerdict] = []
    for attempt in range(1, MAX_ROUNDS + 1):
        with tracing.span("writer", "agent", {"notes": notes}):
            copy_text = writer({"is_pilot": profile.is_pilot, "items": len(cart)}, notes)
        card = build_card(cart, profile, registry, allowance_cents, copy_text, ordered)
        page = render_html(card)
        with tracing.span("critic", "agent") as step:
            step.output = verdict = review(page, cart, profile, registry, copy_text, ordered)
        history.append(verdict)
        result = CardResult(
            card=card, html=page, verdict=verdict, rounds=attempt, history=list(history)
        )
        if verdict.status == "APPROVED":
            break
        notes = verdict.revision_notes
    return result


def card_pdf(card: CareCard) -> bytes:
    base = getSampleStyleSheet()
    dark = colors.HexColor(PALETTE["dark"])
    body = ParagraphStyle("b", parent=base["BodyText"], fontSize=11, leading=15)
    head = ParagraphStyle("h", parent=base["Heading2"], textColor=dark, fontSize=14)
    warn = ParagraphStyle(
        "w", parent=body, backColor=colors.HexColor("#B00020"), textColor=colors.white,
        fontName="Helvetica-Bold", borderPadding=6, spaceBefore=8, spaceAfter=10,
    )  # fmt: skip

    def text(value: str) -> str:
        return escape(value.replace("”", '"').replace("’", "'").replace("‡", "(DP)"))

    story: list = [
        Paragraph(text(card.copy_text.headline), base["Title"]),
        Paragraph(text(card.copy_text.opening), body),
        Paragraph(f"<b>Allergies:</b> {text(card.allergy_badge)}", body),
    ]
    if card.faa_badge:
        style = warn if card.faa_badge == FAA_LABELS["NO_GO"] else body
        story.append(Paragraph(f"Flying: {text(card.faa_badge)}", style))
    rows: list[list] = [["Item", "Product and active ingredients", "Qty", "Total"]]
    for i in card.items:
        detail = f"<b>{text(i.name + i.marks)}</b><br/>{text(i.size)}<br/>{text(i.ingredients)}"
        if i.faa_text:
            detail += f"<br/><b>{text(i.faa_label)}.</b> {text(i.faa_text)}"
        rows.append([i.item_number, Paragraph(detail, body), str(i.quantity), i.line_total])
    rows.append(["", "Total before tax", "", card.total])
    table = Table(rows, colWidths=[45, 345, 35, 65], repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), dark),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("LINEBELOW", (0, 0), (-1, -1), 0.5, dark),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
                ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
            ]
        )
    )
    story += [Spacer(1, 8), table]
    for title, lines in (
        ("Before you use these", card.reminders),
        (card.plan_name, card.benefit),
        ("Important", [*([card.faa_text] if card.faa_text else []), *card.legal]),
    ):
        if lines:
            story.append(Paragraph(text(title), head))
            story += [Paragraph(f"- {text(ln)}", body) for ln in lines]
    buf = BytesIO()
    SimpleDocTemplate(buf, pagesize=letter, title="Member care card").build(story)
    return buf.getvalue()
