"""Creative Studio agents: strategist, copywriter, visual director and project manager."""

from __future__ import annotations

from datetime import date, timedelta

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel

from src.catalog.models import Product
from src.catalog.store import Catalog
from src.studio.schemas import (
    CampaignBrief,
    Channel,
    ClaimItem,
    ComplianceIssue,
    CopyAsset,
    CreativePlan,
    Milestone,
    VisualSpec,
)
from src.utils.llm_factory import get_llm

FEATURED_ITEMS = 6
PLAN_FACTS = [
    "fact:quarterly_load",
    "fact:no_rollover",
    "fact:helps_cover",
    "fact:order_online",
    "fact:order_phone",
    "fact:balance",
    "fact:delivery_time",
    "fact:one_order",
    "fact:stores",
]
# Purple and navy sampled from the booklet's table headers.
PALETTE = {"primary": "#7B1E93", "dark": "#1F1646", "paper": "#FFFFFF", "tint": "#F6F0F8"}


def run_strategist(brief: CampaignBrief, catalog: Catalog) -> CreativePlan:
    """Choose the featured items and the benefit rules the copy may use.

    Rule-based: it can only pick rows that exist, and it avoids Part B/D and dual-purpose
    items unless the brief names them.
    """
    unknown = [c for c in brief.categories if c not in catalog.categories]
    if unknown:
        raise ValueError(f"Not a catalog section: {', '.join(unknown)}")
    if brief.item_numbers:
        missing = [n for n in brief.item_numbers if catalog.get(n) is None]
        if missing:
            raise ValueError(f"Not in the catalog: {', '.join(missing)}")
        chosen = list(dict.fromkeys(brief.item_numbers))
    else:
        by_category = [_eligible(catalog, c) for c in brief.categories]
        chosen = []
        while len(chosen) < FEATURED_ITEMS and any(by_category):  # take turns between sections
            for items in by_category:
                if items and len(chosen) < FEATURED_ITEMS:
                    chosen.append(items.pop(0).item_number)
    if not chosen:
        raise ValueError("No items to feature in these sections. Name the item numbers to use.")
    topics = " and ".join(brief.categories[:2])
    return CreativePlan(
        message=f"Use your {brief.plan_year} OTC benefit for {topics}",
        item_numbers=chosen,
        fact_ids=PLAN_FACTS,
    )


def _eligible(catalog: Catalog, category: str) -> list[Product]:
    """One item per product line, so sizes of the same item don't fill the page."""
    seen: set[str] = set()
    out = []
    for p in catalog.products:
        family = p.name.split(",")[0].split("(")[0].strip().lower()
        if p.category == category and not p.part_b_d and not p.dual_purpose and family not in seen:
            seen.add(family)
            out.append(p)
    return out


def evidence(plan: CreativePlan, catalog: Catalog) -> dict[str, str]:
    refs = [*plan.fact_ids, *(f"item:{n}" for n in plan.item_numbers)]
    return {ref: quote for ref in refs if (quote := catalog.resolve(ref))}


# --- Copywriter ---------------------------------------------------------------------------


def template_copy(brief: CampaignBrief, plan: CreativePlan, catalog: Catalog) -> list[CopyAsset]:
    """Fixed wording filled with catalog values. Needs no language model."""
    d = catalog.data
    first = catalog.get(plan.item_numbers[0])
    if first is None:
        raise ValueError(f"Item {plan.item_numbers[0]} is not in the catalog")

    def claim(text: str, *refs: str) -> ClaimItem:
        return ClaimItem(text=text, citation_ref_ids=list(refs))

    load = claim(
        "Your OTC benefit goes on your HealthSpring Flex card each quarter.", PLAN_FACTS[0]
    )
    expire = claim(
        "Use it before the quarter ends. Unused amounts do not roll over.", PLAN_FACTS[1]
    )
    covers = claim("It helps cover the cost of OTC and health items.", "fact:helps_cover")
    item = claim(f"One item you can order is {first.name}. It is {first.price}.", first.ref_id)
    delivery = claim(
        "Please allow five to seven business days for delivery. "
        "You may place one order per quarter.",
        "fact:delivery_time",
        "fact:one_order",
    )
    stores = claim("You can also use your card in stores that take part.", "fact:stores")
    web = claim(f"Log in at {d.website} to shop.", "fact:order_online")
    call = claim(f"Call {d.phone} (TTY {d.tty}) to order.", "fact:order_phone", "fact:balance")
    headline = claim(f"Your {brief.plan_year} OTC benefit is here to use", PLAN_FACTS[0])
    layouts: dict[Channel, tuple[list[ClaimItem], ClaimItem]] = {
        Channel.CATALOG: ([load, covers, expire, delivery], web),
        Channel.EMAIL: ([load, expire, item, delivery], web),
        Channel.LANDING_PAGE: ([load, covers, expire, stores, delivery], web),
        Channel.DIRECT_MAIL: ([load, expire, item, delivery], call),
        Channel.PAID_SOCIAL: ([expire], web),
    }
    return [
        CopyAsset(
            channel=channel,
            headline=headline,
            body=layouts[channel][0],
            call_to_action=layouts[channel][1],
        )
        for channel in brief.channels
    ]


class _CopySet(BaseModel):
    assets: list[CopyAsset]


COPY_PROMPT = """You write short, warm, clear copy for {brand} members about their
{year} OTC benefit.

Rules:
- Use ONLY the evidence listed below. Every claim must cite the ref ids that support it.
- Copy item names, prices, phone numbers and web addresses exactly as written.
- Write at a 6th to 8th grade reading level. Short sentences. Active voice.
- Never say free, unlimited, guaranteed, best, save, cure, treat or prevent.
- Never promise a health result. Never state an allowance amount.
- Do not write legal notices. They are added later.

Return one asset for each channel: {channels}.
Each needs a headline, 2 to 4 body claims (1 for PAID_SOCIAL) and a call_to_action.

Evidence:
{evidence}"""


def copy_prompt(brief: CampaignBrief, plan: CreativePlan, catalog: Catalog) -> str:
    return COPY_PROMPT.format(
        brand=catalog.data.brand,
        year=brief.plan_year,
        channels=", ".join(brief.channels),
        evidence="\n".join(f"[{r}] {q}" for r, q in evidence(plan, catalog).items()),
    )


def llm_copy(
    brief: CampaignBrief,
    plan: CreativePlan,
    catalog: Catalog,
    issues: list[ComplianceIssue],
    provider: str,
    timeout: int,
) -> list[CopyAsset]:
    """Ask the model for copy, passing back any problems found in its last draft."""
    request = f"Audience: {brief.audience}\nMain message: {plan.message}"
    if issues:
        request += "\n\nYour last draft failed review. Fix these problems:\n" + "\n".join(
            f"- {i.location}: {i.description} {i.suggested_fix}" for i in issues
        )
    llm = get_llm(provider=provider, timeout=timeout).with_structured_output(_CopySet)
    result = llm.invoke(
        [SystemMessage(content=copy_prompt(brief, plan, catalog)), HumanMessage(content=request)]
    )
    return result.assets


# --- Visual director ----------------------------------------------------------------------

_LAYOUTS = {
    Channel.CATALOG: ("catalog.html.j2", "8.5:11"),
    Channel.EMAIL: ("piece.html.j2", "600px wide"),
    Channel.LANDING_PAGE: ("piece.html.j2", "16:9 header"),
    Channel.DIRECT_MAIL: ("piece.html.j2", "6:9 card"),
    Channel.PAID_SOCIAL: ("piece.html.j2", "1:1"),
}


def run_visual_director(brief: CampaignBrief) -> list[VisualSpec]:
    """Assign an approved layout per channel and write a safe brief for a photographer
    or image model. No image is generated here."""
    return [
        VisualSpec(
            channel=channel,
            template=_LAYOUTS[channel][0],
            aspect_ratio=_LAYOUTS[channel][1],
            palette=PALETTE,
            image_prompt=(
                "Natural-light photo of older adults of different ethnic backgrounds and abilities "
                "in everyday settings at home, relaxed and engaged. No logos, no text, no product "
                "packaging, no before-and-after, no suggestion of a medical result."
            ),
            accessibility_notes=(
                "Text at least 16px. Contrast at least 4.5:1. Alt text on every product photo."
            ),
        )
        for channel in brief.channels
    ]


# --- Project manager ----------------------------------------------------------------------

# (task, owner, working days, only for this channel). Suggested durations, not legal deadlines.
_TASKS: list[tuple[str, str, int, Channel | None]] = [
    ("Review copy, prices and legal text", "Compliance", 3, None),
    ("Get a CMS material ID", "Compliance", 5, None),
    ("Test the email in common mail programs", "Marketing", 2, Channel.EMAIL),
    ("Check the web catalog on phone and desktop", "Web team", 2, Channel.CATALOG),
    ("Proof the print catalog", "Print vendor", 5, Channel.CATALOG),
    ("Proof the mail piece", "Print vendor", 3, Channel.DIRECT_MAIL),
    ("Brief customer care on the campaign", "Customer care", 1, None),
    ("Publish", "Marketing", 1, None),
]


def _add_workdays(day: date, count: int) -> date:
    while count > 0:
        day += timedelta(days=1)
        count -= day.weekday() < 5
    return day


def run_project_manager(brief: CampaignBrief, today: date) -> list[Milestone]:
    """Suggested timeline from review to launch, one task after another."""
    milestones = []
    start = _add_workdays(today, 1)
    for task, owner, days, channel in _TASKS:
        if channel is not None and channel not in brief.channels:
            continue
        due = _add_workdays(start, days - 1)
        milestones.append(Milestone(task=task, owner=owner, start=start, due=due))
        start = _add_workdays(due, 1)
    return milestones
