"""Module 4: turn the gap matrix into tasks, one list for each product."""

from __future__ import annotations

from shared import db as store
from shared.config import CHANNELS
from shared.discovery import Leader
from shared.schemas import FeedItem, Gap

PURPOSE = {
    "pdp": "Rebuild the product page",
    "blog": "Publish a guide that answers shopper questions",
    "reddit": "Join the discussion openly as the brand",
    "facebook": "Teach the community what to look for",
    "youtube": "Film a short explainer",
    "syndication": "Place expert articles where answer engines look",
}


def entities(item: FeedItem, brand: str) -> list[str]:
    """Names to use the same way everywhere, so engines link them to one product."""
    return [brand, item.name, *(i.name for i in item.ingredients[:4]), *item.certifications]


def _why(g: Gap, leader: Leader | None) -> str:
    if g.behind and leader:
        return f"{leader.name} meets {g.leader:.0%} of this and we meet {g.ours:.0%}."
    return f"We meet {g.ours:.0%} of this. The leader is not ahead, so it is open ground."


def plan(
    audit_id: int, product_id: int, item: FeedItem, gaps: list[Gap], leader: Leader | None,
    words: list[str], brand: str,
) -> list[store.ActionPlan]:  # fmt: skip
    """One writing task per channel, and one task for each gap that only a person can close."""
    rows = []

    def task(channel: str, found: list[Gap], title: str, status: str) -> None:
        lift = round(sum(g.lift for g in found), 1)
        steps = [f"- {g.label}: {g.fix} {_why(g, leader)}" for g in found]
        if channel == "blog" and leader and leader.help_pages:
            steps.append(f"- {leader.name} has {leader.help_pages} help pages on this topic.")
        if status != "needs_person":
            steps.append(f"- Use these names the same way: {', '.join(entities(item, brand))}.")
        first = min((g.priority for g in found), key=("high", "medium", "low").index, default="low")
        rows.append(
            store.ActionPlan(
                audit_id=audit_id, product_id=product_id, channel=channel, priority=first,
                expected_lift=lift, task_title=title, task_instructions="\n".join(steps),
                target_keywords_json=words, status=status,
            )
        )  # fmt: skip

    for channel in CHANNELS:
        found = [g for g in gaps if g.channel == channel and not g.needs_person]
        if found:
            task(channel, found, PURPOSE[channel], "accepted")
    for g in gaps:
        if g.needs_person:
            task(g.channel, [g], g.label, "needs_person")
    return sorted(rows, key=lambda r: -r.expected_lift)
