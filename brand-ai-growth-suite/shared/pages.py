"""Reads countable facts from a page's HTML, and builds our own page from Markdown."""

from __future__ import annotations

import html
import json
import re
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin, urlsplit

from markdown_it import MarkdownIt

from shared.schemas import PageFacts, QuestionBlock

_BLOCKS = {"p", "li", "td", "th", "div", "h1", "h2", "h3", "h4", "tr", "section", "br", "summary"}
_REVIEWER = re.compile(
    r"\b(?:reviewed|written|approved) by[^.]{0,60}?\b"
    r"(?:M\.?D\.?|R\.?D\.?N?\.?|Ph\.?D\.?|Pharm\.?D\.?|registered dietitian)(?![\w])"
)
_SOURCE = re.compile(r"(?:pubmed\.ncbi|ncbi\.nlm|\.nih\.gov|medlineplus\.gov|doi\.org)")
_VIDEO = re.compile(r"youtube|youtu\.be|vimeo")


class _Reader(HTMLParser):
    """Splits a page into (tag, text) blocks and notes links, images, tables and JSON-LD."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[tuple[str, str]] = []
        self.links: list[str] = []
        self.images: list[tuple[str, str]] = []
        self.videos: list[str] = []
        self.tables: list[str] = []
        self.ld: list[str] = []
        self.title = self.description = ""
        self._tag, self._words = "", ""
        self._in = ""  # "title", "ld" or "skip"
        self._row = 0

    def _flush(self) -> None:
        text = " ".join(self._words.split())
        if text:
            self.blocks.append((self._tag, text))
        self._words = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        if tag == "script":
            self._in = "ld" if a.get("type") == "application/ld+json" else "skip"
            if self._in == "ld":
                self.ld.append("")
        elif tag in ("style", "noscript", "svg"):
            self._in = "skip"
        elif tag == "title" and not self.title:
            self._in = "title"
        elif tag == "meta" and a.get("name", "").lower() == "description":
            self.description = a.get("content", "")
        elif tag == "a" and a.get("href"):
            self.links.append(a["href"])
        elif tag == "img":
            self.images.append((a.get("src") or a.get("data-src", ""), a.get("alt", "").strip()))
        elif tag in ("iframe", "video", "source") and (
            tag != "iframe" or _VIDEO.search(a.get("src", ""))
        ):
            if a.get("src"):
                self.videos.append(a["src"])
        elif tag == "table":
            self.tables.append("")
            self._row = 0
        if tag == "tr":
            self._row += 1
        if tag in _BLOCKS:
            self._flush()
            self._tag = tag

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "noscript", "svg", "title"):
            self._in = ""
        if tag in _BLOCKS:
            self._flush()
            self._tag = ""

    def handle_data(self, data: str) -> None:
        if self._in == "ld":
            self.ld[-1] += data
        elif self._in == "title":
            self.title += data
        elif not self._in:
            self._words += data
            if self.tables and self._row == 1 and self._tag in ("th", "td"):
                self.tables[-1] += f" {data}"

    def close(self) -> None:
        super().close()
        self._flush()


def nodes(blocks: list[str]) -> list[dict[str, Any]]:
    """Every JSON-LD object on the page, however it is nested."""
    found: list[dict[str, Any]] = []

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            if "@type" in value:
                found.append(value)
            for v in value.values():
                walk(v)
        elif isinstance(value, list):
            for v in value:
                walk(v)

    for text in blocks:
        try:
            walk(json.loads(text))
        except (ValueError, RecursionError):
            continue  # broken markup counts as missing
    return found


def _types(node: dict[str, Any]) -> list[str]:
    kind = node["@type"]
    return [str(k) for k in (kind if isinstance(kind, list) else [kind])]


def read(page: str, url: str) -> PageFacts:
    r = _Reader()
    r.feed(page)
    r.close()
    host = urlsplit(url).netloc.removeprefix("www.")
    links = {urljoin(url, x).split("#")[0] for x in r.links}
    inside = {x for x in links if urlsplit(x).netloc.removeprefix("www.") == host} - {url}
    schema = nodes(r.ld)
    product = next((n for n in schema if "Product" in _types(n)), {})
    brand = product.get("brand", "")
    text = " ".join(t for _, t in r.blocks)

    def heads(tag: str) -> list[str]:
        return [t for k, t in r.blocks if k == tag]

    questions = []
    for i, (tag, head) in enumerate(r.blocks):
        if tag in ("h2", "h3", "h4", "summary") and head.endswith("?"):
            answer = r.blocks[i + 1] if i + 1 < len(r.blocks) else ("", "")
            if answer[0] in ("p", "div", ""):
                block = QuestionBlock(question=head, answer=answer[1], words=len(answer[1].split()))
                questions.append(block)
    return PageFacts(
        title=" ".join(r.title.split()),
        description=r.description,
        h1=heads("h1"),
        h2=heads("h2"),
        h3=heads("h3"),
        schema_types=sorted({t for n in schema for t in _types(n)}),
        schema_name=str(product.get("name", "")),
        schema_brand=str(brand.get("name", "") if isinstance(brand, dict) else brand),
        internal_links=len(inside),
        images=len(r.images),
        images_with_alt=sum(1 for _, alt in r.images if alt),
        image_urls=[urljoin(url, src) for src, _ in r.images if src and "data:" not in src][:12],
        videos=list(dict.fromkeys(r.videos)),
        tables=[" ".join(t.split()) for t in r.tables],
        citations=sorted(x for x in links if _SOURCE.search(x)),
        reviewer=bool(_REVIEWER.search(text)),
        questions=questions,
        text=text,
    )


_markdown = MarkdownIt("commonmark", {"html": False}).enable("table")


def to_html(markdown: str) -> str:
    return str(_markdown.render(markdown))


def build(title: str, description: str, markdown: str, schema: dict[str, Any] | None) -> str:
    """A complete page. A script tag can't be closed early from inside the JSON-LD."""
    ld = ""
    if schema:
        body = json.dumps(schema, ensure_ascii=False).replace("<", "\\u003c")
        ld = f'<script type="application/ld+json">{body}</script>\n'
    return (
        '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">\n'
        f"<title>{html.escape(title)}</title>\n"
        f'<meta name="description" content="{html.escape(description)}">\n{ld}</head>\n'
        f"<body>\n<h1>{html.escape(title)}</h1>\n{to_html(markdown)}</body></html>\n"
    )
