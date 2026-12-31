"""Builds the feed files from approved drafts only. Written to disk and served under /feeds/."""

from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from shared import db, pages
from sqlalchemy import select
from sqlalchemy.orm import Session

G = "http://base.google.com/ns/1.0"
ET.register_namespace("g", G)


def approved(s: Session) -> list[db.ContentAsset]:
    """The newest published feed text of each product."""
    query = select(db.ContentAsset).where(
        db.ContentAsset.program == "feeds", db.ContentAsset.status == "published"
    )
    newest = {a.product_id: a for a in s.scalars(query.order_by(db.ContentAsset.id))}
    return list(newest.values())


def slug(sku: str) -> str:
    return re.sub(r"[^a-z0-9-]+", "-", sku.lower()).strip("-")


def google_xml(rows: list[dict[str, Any]], brand: str, site: str) -> str:
    root = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(root, "channel")
    for tag, text in (("title", brand), ("link", site), ("description", f"Products of {brand}")):
        ET.SubElement(channel, tag).text = text
    for row in rows:
        item = ET.SubElement(channel, "item")
        for key, value in row.items():
            for one in value if isinstance(value, list) else [value]:
                node = ET.SubElement(item, f"{{{G}}}{key}")
                if isinstance(one, dict):
                    for k, v in one.items():
                        ET.SubElement(node, f"{{{G}}}{k}").text = str(v)
                else:
                    node.text = str(one)
    ET.indent(root)
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


def openai_csv(rows: list[dict[str, Any]]) -> str:
    fields = list(dict.fromkeys(k for r in rows for k in r))
    out = io.StringIO()
    writer = csv.DictWriter(out, fields, lineterminator="\n")
    writer.writeheader()
    for r in rows:
        writer.writerow(
            {k: str(v).lower() if isinstance(v, bool) else ",".join(v) if isinstance(v, list) else v
             for k, v in r.items()}
        )  # fmt: skip
    return out.getvalue()


def files(s: Session, brand: str, site: str) -> dict[str, str]:
    """Every feed file by name. Products without a picture or stock status are left out of the
    shopping feeds, because the engines reject them."""
    done = approved(s)
    ready = [a.payload_json for a in done if not a.payload_json["missing"]]
    for_ai = [r["openai"] for r in ready if "openai" in r]
    out = {
        "openai.jsonl": "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in for_ai),
        "openai.csv": openai_csv(for_ai),
        "google.xml": google_xml([r["google"] for r in ready if "google" in r], brand, site),
    }
    lines = [f"# {brand}", "", "> Dietary supplements. Facts, amounts and warnings per product.",
             "", "## Products", ""]  # fmt: skip
    for a in done:
        p = a.payload_json
        if "markdown" not in p:
            continue
        name = slug(p["sku"])
        out[f"{name}.md"] = p["markdown"]
        out[f"{name}.html"] = pages.build(p["title"], p["summary"], a.body_markdown,
                                          a.schema_json_ld)  # fmt: skip
        lines.append(f"- [{p['title']}](/feeds/{name}.md): {p['summary']}")
    out["llms.txt"] = "\n".join(lines) + "\n"
    return out


def write(s: Session, folder: Path, brand: str, site: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    made = files(s, brand, site)
    for old in folder.iterdir():  # a product that was withdrawn must not stay behind
        if old.is_file() and old.name not in made:
            old.unlink()
    for name, text in made.items():
        (folder / name).write_text(text, encoding="utf-8", newline="\n")
    return folder
