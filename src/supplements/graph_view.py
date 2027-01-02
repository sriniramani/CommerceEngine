"""Draw the part of the graph an answer walked, as one SVG with no script.

Three columns: the question and what the person told us, the ingredients, and the studies and
products. Every line meets an ingredient, which is where the graph joins. Each line can be
read in words in the list next to the picture, so nothing depends on colour or on hovering.
"""

from __future__ import annotations

from html import escape
from textwrap import wrap

from src.supplements.graph_rag import Answer, Node

COLUMNS = (
    ("The question, and what to watch", ("need", "topic", "group", "medicine", "point", "effect")),
    ("Ingredients", ("ingredient",)),
    ("Studies, foods, pages and products", ("study", "helper", "food", "page", "product")),
)
WIDE, GAP, HIGH, SPACE, TOP, MOST = 270, 120, 46, 12, 52, 9
ORDER = {
    "medicine": 1,
    "effect": 2,
    "point": 1,
    "food": 1,
    "page": 2,
    "product": 3,
}  # the later kinds in a column
INK, SOFT, LINE, PAPER = "#1d2a33", "#53636e", "#9aa8b1", "#ffffff"
WARN, FILL = "#b3261e", {
    "you": "#e8edf1", "medicine": "#fdeceb", "effect": "#fdeceb", "ingredient": "#e2f1ec",
    "need": "#e6edfb", "topic": "#e6edfb", "study": "#f3eefb", "product": "#fdf3de",
    "group": "#e6edfb", "point": "#e6edfb", "helper": "#e2f1ec", "food": "#eef6dc",
    "page": "#e8edf1",
}  # fmt: skip
KIND = {"study": "Study", "product": "Product", "medicine": "Medicine", "effect": "Side effect",
        "need": "Need", "topic": "Topic", "ingredient": "Ingredient", "you": "",
        "group": "People", "point": "What it does", "helper": "Nutrient",
        "food": "Food", "page": "Official page"}  # fmt: skip


def _box(node: Node, x: int, y: int) -> str:
    lines = wrap(node.label, 35)[:2]
    if len(wrap(node.label, 35)) > 2:
        lines[1] = lines[1][:33].rstrip() + "…"
    edge = f'stroke="{WARN}" stroke-width="2" stroke-dasharray="5 3"' if node.held else (
        f'stroke="{LINE}"'
    )  # fmt: skip
    kind = "Held back" if node.held else KIND[node.kind]
    text = "".join(
        f'<text x="{x + 12}" y="{y + (19 if len(lines) > 1 else 28) + 16 * n}" font-size="13" '
        f'fill="{INK}">{escape(line)}</text>'
        for n, line in enumerate(lines)
    )
    return (
        f"<g><title>{escape(f'{kind}: {node.label}' if kind else node.label)}</title>"
        f'<rect x="{x}" y="{y}" width="{WIDE}" height="{HIGH}" rx="8" '
        f'fill="{FILL[node.kind]}" {edge}/>{text}</g>'
    )


def draw(answer: Answer) -> str:
    """The SVG, or "" when the answer walked nothing."""
    if not answer.edges:
        return ""
    ordered = sorted(answer.nodes, key=lambda n: ORDER.get(n.kind, 0))
    place: dict[str, tuple[int, int]] = {}
    boxes, heads, tallest = [], [], 0
    used = [(t, kinds) for t, kinds in COLUMNS if any(n.kind in kinds for n in answer.nodes)]
    for c, (title, kinds) in enumerate(used):
        x = 8 + c * (WIDE + GAP)
        rows = [n for n in ordered if n.kind in kinds]
        heads.append(
            f'<text x="{x}" y="24" font-size="13" font-weight="600" fill="{SOFT}">'
            f"{escape(title)}</text>"
        )
        for r, node in enumerate(rows[:MOST]):
            y = TOP + r * (HIGH + SPACE)
            place[node.id] = (x, y)
            boxes.append(_box(node, x, y))
        if len(rows) > MOST:
            y = TOP + MOST * (HIGH + SPACE)
            boxes.append(
                f'<text x="{x}" y="{y + 14}" font-size="13" fill="{SOFT}">and '
                f"{len(rows) - MOST} more, listed below</text>"
            )
        tallest = max(tallest, min(len(rows), MOST) + (len(rows) > MOST) * 0.5)
    lines = []
    for e in answer.edges:
        if e.start not in place or e.end not in place or "ingredient:" not in e.start + e.end:
            continue
        (ax, ay), (bx, by) = place[e.start], place[e.end]
        ay, by = ay + HIGH // 2, by + HIGH // 2
        start, end = (ax + WIDE, bx) if ax < bx else (ax, bx + WIDE)
        mid = (start + end) // 2
        path = f"M{start} {ay} C{mid} {ay},{mid} {by},{end} {by}"
        style = f'stroke="{WARN}" stroke-dasharray="5 3"' if e.warns else f'stroke="{LINE}"'
        lines.append(
            f'<path d="{path}" fill="none" stroke-width="1.6" {style}>'
            f"<title>{escape(f'{e.says} ({e.source})')}</title></path>"
        )
    wide = 16 + len(used) * WIDE + (len(used) - 1) * GAP
    high = int(TOP + tallest * (HIGH + SPACE) + 8)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {wide} {high}" role="img" '
        f'aria-label="The links behind this answer" style="width:100%;max-width:{wide}px;'
        f'background:{PAPER};border-radius:10px;font-family:system-ui,sans-serif">'
        f"{''.join(heads)}{''.join(lines)}{''.join(boxes)}</svg>"
    )
