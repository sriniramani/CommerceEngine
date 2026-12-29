"""Turns approved copy and catalog rows into HTML and PDF. No language model is involved."""

from __future__ import annotations

import base64
from collections.abc import Callable
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

import yaml
from jinja2 import Environment, FileSystemLoader, StrictUndefined
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from src.catalog.store import DEFAULT_CATALOG_PATH, Catalog
from src.studio.agents import PALETTE
from src.studio.schemas import Channel, CopyAsset, StudioState

IMAGE_DIR = DEFAULT_CATALOG_PATH.parent / "images"
MATERIAL_ID_PENDING = "Material ID: pending. Not for distribution."

_env = Environment(
    loader=FileSystemLoader(Path(__file__).with_name("templates")),
    autoescape=True,
    undefined=StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
)


@lru_cache(maxsize=1)
def _disclaimer_config() -> list[dict]:
    path = Path(__file__).with_name("disclaimers.yaml")
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def disclaimers(catalog: Catalog) -> list[str]:
    """Fixed legal text, copied from the catalog where the booklet provides it."""
    out = []
    for block in _disclaimer_config():
        text = catalog.fact(block["ref"]).quote if "ref" in block else block["text"]
        out.append(block.get("prefix", "") + text)
    return out


def data_uri(item_number: str) -> str:
    """Inline image, for previews that must work without other files."""
    path = IMAGE_DIR / f"{item_number}.jpg"
    if not path.exists():
        return ""
    return "data:image/jpeg;base64," + base64.b64encode(path.read_bytes()).decode()


def relative_path(item_number: str) -> str:
    return f"images/{item_number}.jpg" if (IMAGE_DIR / f"{item_number}.jpg").exists() else ""


def _material_line(material_id: str | None) -> str:
    return material_id or MATERIAL_ID_PENDING


def render_html(
    state: StudioState,
    asset: CopyAsset,
    catalog: Catalog,
    material_id: str | None = None,
    image: Callable[[str], str] = relative_path,
) -> str:
    context = {
        "d": catalog.data,
        "asset": asset,
        "palette": PALETTE,
        "legal": disclaimers(catalog),
        "material_line": _material_line(material_id),
        "image": image,
    }
    if asset.channel == Channel.CATALOG:
        sections = [
            (c, [p for p in catalog.products if p.category == c]) for c in catalog.categories
        ]
        return _env.get_template("catalog.html.j2").render(sections=sections, **context)
    numbers = state.plan.item_numbers if state.plan else []
    products = [p for n in numbers if (p := catalog.get(n))]
    if asset.channel == Channel.PAID_SOCIAL:
        products = products[:3]
    return _env.get_template("piece.html.j2").render(products=products, **context)


def render_catalog_pdf(asset: CopyAsset, catalog: Catalog, material_id: str | None = None) -> bytes:
    """Print edition of the full catalog."""
    dark, primary = colors.HexColor(PALETTE["dark"]), colors.HexColor(PALETTE["primary"])
    base = getSampleStyleSheet()
    body = ParagraphStyle("b", parent=base["BodyText"], fontSize=11, leading=15)
    cell = ParagraphStyle("c", parent=base["BodyText"], fontSize=9.5, leading=12)
    small = ParagraphStyle("s", parent=base["BodyText"], fontSize=8.5, leading=11)
    title = ParagraphStyle("t", parent=base["Title"], textColor=dark, fontSize=26, leading=32)
    d = catalog.data

    def text(value: str) -> str:
        # The built-in PDF fonts cannot be relied on for curly quotes or the double dagger.
        return escape(value.replace("”", '"').replace("’", "'").replace("‡", "(DP)"))

    story: list = [Paragraph(text(f"{d.brand} {d.program} Catalog"), title)]
    story.append(Paragraph(f"<b>{text(asset.headline.text)}</b>", body))
    story += [Paragraph(text(c.text), body) for c in asset.body]
    story.append(Paragraph(f"<b>{text(asset.call_to_action.text)}</b>", body))
    story.append(Paragraph("Items marked * or (DP) have extra rules. See the last page.", body))
    for category in catalog.categories:
        # The section title is a table row, so it stays with its items and repeats on each page.
        rows: list[list] = [
            [text(category).replace("&amp;", "&"), "", "", "", "", ""],
            ["Item #", "", "Product", "Strength", "Size", "Price"],
        ]
        for p in catalog.products:
            if p.category != category:
                continue
            path = IMAGE_DIR / f"{p.item_number}.jpg"
            picture = Image(str(path), 0.42 * inch, 0.33 * inch) if path.exists() else ""
            if picture:
                picture._restrictSize(0.45 * inch, 0.33 * inch)
            marks = ("*" if p.part_b_d else "") + (" ‡" if p.dual_purpose else "")
            name = Paragraph(text(p.name + marks), cell)
            strength = Paragraph(text(p.strength), cell)
            rows.append([p.item_number, picture, name, strength, p.packaging, p.price])
        widths = [0.6 * inch, 0.6 * inch, 3.3 * inch, 1.3 * inch, 0.8 * inch, 0.7 * inch]
        table = Table(rows, colWidths=widths, repeatRows=2, spaceBefore=14)
        table.setStyle(
            TableStyle(
                [
                    ("SPAN", (0, 0), (-1, 0)),
                    ("NOSPLIT", (0, 0), (-1, min(3, len(rows) - 1))),
                    ("BACKGROUND", (0, 0), (-1, 0), dark),
                    ("BACKGROUND", (0, 1), (-1, 1), primary),
                    ("TEXTCOLOR", (0, 0), (-1, 1), colors.white),
                    ("FONTSIZE", (0, 0), (-1, -1), 9.5),
                    ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 13),
                    ("BOTTOMPADDING", (0, 0), (-1, 0), 8),
                    ("LINEBELOW", (0, 2), (-1, -1), 0.4, dark),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("ALIGN", (-1, 0), (-1, -1), "RIGHT"),
                ]
            )
        )
        story.append(table)
    story.append(Spacer(1, 18))
    story += [Paragraph(text(block), small) for block in disclaimers(catalog)]

    def footer(canvas, doc) -> None:
        canvas.setFont("Helvetica", 8)
        canvas.drawString(0.6 * inch, 0.4 * inch, f"{d.website}   {_material_line(material_id)}")
        canvas.drawRightString(7.9 * inch, 0.4 * inch, str(doc.page))

    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=letter,
        title=f"{d.brand} {d.program} Catalog",
        bottomMargin=0.7 * inch,
        leftMargin=0.6 * inch,
        rightMargin=0.6 * inch,
    )
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()
