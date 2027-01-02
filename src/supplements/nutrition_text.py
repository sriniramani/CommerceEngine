"""Turn the textbook's PDF text into clean passages with page numbers.

Left out: page footers, references, captions, tables and the "learning activities" boxes. Tables are
typed into `nutrition.yaml` from the printed pages, because their columns shift when extracted.
"""

from __future__ import annotations

import re
import subprocess
from collections import Counter
from pathlib import Path
from typing import NamedTuple

FRONT = 42  # PDF page = printed page + 42
PASSAGE_WORDS = 130
_FOOTER = re.compile(r"^(?:(\d{1,4}) \| (?P<a>[A-Z].{2,90})|(?P<b>[A-Z].{2,90}) \| (\d{1,4}))$")
_SKIP = re.compile(
    r"https?:|\bwww\.|\bdoi\b|\bAccessed\b|\bRetrieved\b|\bet al\b|\bUpdated (?:in )?[A-Z]|"
    r"\bPublished\b.*\d{4}|\bUniversity Press\b|\bNational Academ(?:y|ies) Press\b|\(\d{4}\)\.|"
    r"\b\d{4};\s?\d+|\bCC BY\b|\bImage by\b|\bpublic domain\b|^(?:Sources?:|Figure \d|Table \d|"
    r"Technology Note|\d+\. [A-Z][a-z]+,? [A-Z]{1,3}\b)|learning activit|^Learning Objectives|"
    r"University of Hawai.i at M|humannutrition2e|View it online|element has been excluded",
    re.I,
)


class Passage(NamedTuple):
    page: int  # printed page on which it starts
    section: str
    text: str


def read_pdf(pdf: Path) -> list[str]:
    """One string per PDF page, in reading order. Needs `pdftotext` from Poppler or Xpdf."""
    out = subprocess.run(["pdftotext", "-enc", "UTF-8", str(pdf), "-"], capture_output=True,
                         check=True)  # fmt: skip
    return out.stdout.decode("utf-8").split("\f")


def _is_prose(line: str) -> bool:
    """A sentence, not a row of a table: enough words, few numbers and few capitals in a row."""
    parts = line.split()
    odd = sum(bool(re.match(r"[\d<>*–—.,/%()]+$|[A-Z]", w)) for w in parts)
    return len(parts) >= 7 and odd <= len(parts) * 0.45 and bool(re.search(r"[.!?:]", line))


def paragraphs(pages: list[str]) -> list[Passage]:
    """Whole paragraphs, joined where one runs over to the next page."""
    out: list[Passage] = []
    section = ""
    open_ended = False  # the last paragraph has no full stop yet
    for n, page in enumerate(pages[FRONT:], 1):
        lines = [re.sub(r"\s+", " ", x).strip() for x in page.splitlines()]
        footer = next((m for x in reversed(lines) if (m := _FOOTER.match(x))), None)
        if footer:
            section = footer["a"] or footer["b"]
        for line in lines:
            if not _FOOTER.match(line):  # a footer can share a line with the text
                line = re.sub(rf"\b{n} \| [A-Z].*$", "", line).strip()
            if not line or _FOOTER.match(line) or _SKIP.search(line):
                continue
            if open_ended and out and out[-1].page >= n - 1 and re.match(r"[a-z(0-9]", line):
                last = out[-1].text
                glue = "" if re.search(r"[a-z]-$", last) else " "
                out[-1] = out[-1]._replace(text=(last.removesuffix("-") if not glue else last)
                                           + glue + line)  # fmt: skip
            elif _is_prose(line):
                out.append(Passage(n, section, line))
            else:
                continue
            open_ended = not re.search(r"[.!?:][”\")\d,]*$", line)
    joined = _lost_hyphens(pages)
    return [
        p._replace(text=re.sub(r"[A-Za-z]{6,}", lambda m: joined.get(m[0], m[0]), _tidy(p.text)))
        for p in out
        if _is_prose(p.text)
    ]


def _lost_hyphens(pages: list[str]) -> dict[str, str]:
    """ "betacarotene" to "beta-carotene". The extractor drops a hyphen at the end of a line, so a
    word is mended when the book spells it with a hyphen more often than without."""
    text = " ".join(pages)
    plain = Counter(re.findall(r"[A-Za-z]{6,}", text))
    hyphened = Counter(re.findall(r"\b[A-Za-z]{2,}-[a-z]{2,}\b", text))
    return {w.replace("-", ""): w for w, n in hyphened.items() if 0 < plain[w.replace("-", "")] < n}


def _tidy(text: str) -> str:
    text = re.sub(r"(?<=[a-z][.,”])\d{1,3}(?=\s|$|[A-Z])", " ", text)  # note numbers
    text = re.sub(r"\s*\((?:see )?(?:Figure|Table)[^)]*\)", "", text)
    text = re.sub(r"\bB ?(1|2|3|5|6|7|9|12)\s+(?=\))", r"B\1", text)
    return re.sub(r"\s+", " ", text).strip()


_END = re.compile(r"(?<=[a-z0-9)”%][.!?])\s+(?=[A-Z“])|(?<=[.!?]”)\s+(?=[A-Z“])")


def sentences(text: str) -> list[str]:
    return [s.strip() for s in _END.split(text) if s.strip()]


def passages(pages: list[str]) -> list[Passage]:
    """Paragraphs joined or split into pieces of about 130 words, never across sections."""
    out: list[Passage] = []
    for p in paragraphs(pages):
        for s in sentences(p.text):
            last = out[-1] if out else None
            if (last and last.section == p.section and p.page - last.page <= 1
                    and len(last.text.split()) + len(s.split()) <= PASSAGE_WORDS):  # fmt: skip
                out[-1] = last._replace(text=f"{last.text} {s}")
            else:
                out.append(Passage(p.page, p.section, s))
    return [p for p in out if len(p.text.split()) >= 12]
