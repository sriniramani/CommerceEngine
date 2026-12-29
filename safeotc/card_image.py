"""Designer: draws the care card as a PNG.

Drawn by code, not an image model, because a generated picture can misspell a drug name or change
a waiting time. An image model may supply decoration only (see docs/architecture.md).
"""

from __future__ import annotations

from io import BytesIO

from PIL import Image, ImageDraw, ImageFont

from src.studio.care_card import ASK_AME, FAA_LABELS, CareCard

WIDTH, MARGIN = 1080, 56
INK, MUTED, LINE = "#0F172A", "#475569", "#CBD5E1"
TONES = {"good": "#047857", "warn": "#92400E", "stop": "#BE123C"}


def draw_card(card: CareCard) -> bytes:
    """Measure first, then draw on a canvas of that height, so nothing is ever cut off."""
    _, height = _draw(card, 1)
    image, _ = _draw(card, height)
    out = BytesIO()
    image.save(out, "PNG", optimize=True)
    return out.getvalue()


def _draw(card: CareCard, height: int) -> tuple[Image.Image, int]:
    image = Image.new("RGB", (WIDTH, height), "white")
    draw = ImageDraw.Draw(image)

    def font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
        return ImageFont.load_default(size)

    y = MARGIN

    def wrap(text: str, size: int, right: str = "") -> list[str]:
        text = text.replace("’", "'").replace("”", '"').replace("‡", " (dual purpose)")
        face, line = font(size), ""
        limit = WIDTH - 2 * MARGIN - (170 if right else 0)
        lines = []
        for word in text.split():
            trial = f"{line} {word}".strip()
            if draw.textlength(trial, face) > limit and line:
                lines.append(line)
                line = word
            else:
                line = trial
        return [*lines, line]

    def write(text: str, size: int = 28, fill: str = INK, right: str = "") -> None:
        nonlocal y
        lines, face = wrap(text, size, right), font(size)
        if right:
            draw.text((WIDTH - MARGIN - draw.textlength(right, face), y), right, fill, face)
        for part in lines:
            draw.text((MARGIN, y), part, fill, face)
            y += int(size * 1.4)

    def band(text: str, tone: str) -> None:
        nonlocal y
        top, y = y, y + 14
        bottom = top + 27 + len(wrap(text, 28)) * 39
        draw.rounded_rectangle((MARGIN - 16, top, WIDTH - MARGIN + 16, bottom), 14, TONES[tone])
        write(text, 28, "white")
        y = bottom + 14

    write(card.copy_text.headline, 52)
    write(card.copy_text.opening, 28, MUTED)
    y += 16
    band(f"Allergies: {card.allergy_badge}", "good" if card.allergy_cleared else "warn")
    if card.faa_badge:
        warn = {FAA_LABELS["CONDITIONAL_GROUND_TRIAL"]: "warn", ASK_AME: "warn"}
        tone = {**warn, FAA_LABELS["NO_GO"]: "stop"}.get(card.faa_badge, "good")
        band(f"Flying: {card.faa_badge}", tone)
    for item in card.items:
        draw.line((MARGIN, y, WIDTH - MARGIN, y), LINE, 2)
        y += 18
        write(f"{item.name}{item.marks}", 32, INK, item.line_total)
        write(f"Item {item.item_number}  x{item.quantity}  {item.size}", 26, MUTED)
        write(f"Active ingredients: {item.ingredients}", 26, MUTED)
        if item.faa_text:
            stop = item.faa_status == "NO_GO"
            write(f"{item.faa_label}. {item.faa_text}", 26, TONES["stop"] if stop else INK)
        y += 14
    draw.line((MARGIN, y, WIDTH - MARGIN, y), LINE, 2)
    y += 18
    write("Total before tax", 34, INK, card.total)
    y += 14
    for line in [*card.reminders, *card.legal]:
        write(line, 24, MUTED)
        y += 6
    return image, y + MARGIN
