"""Bring in the latest supplement recalls, warnings and news from the FDA, read with Firecrawl.

    pip install -e ".[updates]"
    python -m src.supplements.updates --work FOLDER

Firecrawl's free mode needs no key and is limited. Set FIRECRAWL_API_KEY for more pages. Only
fda.gov is read, with Firecrawl's plain proxy, so a page that refuses automated reading stays
unread. When the free limit runs out, simple pages are read directly from FDA instead. Text is kept
as FDA wrote it. No model reads or rewrites it.

Pages are kept in FOLDER for a day. The run stops, and the old file stays, if a list comes back
shorter than the total FDA states on the page.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import time
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urljoin

from pydantic import BaseModel, Field

from src.supplements.build import SECONDS_BETWEEN_CALLS, fetch
from src.supplements.models import DATA_DIR, Supplement, get_inventory

FILE = DATA_DIR / "updates.json"
FDA = "https://www.fda.gov/"
RECALLS = FDA + "safety/recalls-market-withdrawals-safety-alerts"
_NOTES = FDA + "drugs/medication-health-fraud-notifications/"
WARNINGS = (  # one list for each of FDA's topics
    _NOTES + "weight-loss-product-notifications",
    FDA + "drugs/medication-health-fraud/tainted-sexual-enhancement-products",
    _NOTES + "pain-and-arthritis-products-containing-hidden-ingredients",
    _NOTES + "sleep-skin-bodybuilding-and-other-product-notifications",
)
NEWS = FDA + "food/news-events-cfsan/cfsan-constituent-updates"
WARNING_DAYS, NEWS_DAYS = 365, 730
DAY = 86_400
# FDA's table shows ten rows. This picks its own "100 rows" option.
SHOW_100 = (
    "const s=document.querySelector('select[name$=_length]');"
    "if(s){s.value='100';s.dispatchEvent(new Event('change',{bubbles:true}));}"
)
_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)[^)]*\)")
Read = Callable[[str, bool], str]
WHOLE = "All table rows are in this page."


class UpdateError(RuntimeError):
    """The FDA pages could not be read in full."""


class LimitError(UpdateError):
    """Firecrawl's limit is used up. A later run carries on from the saved pages."""


class Recall(BaseModel):
    date: str
    brand: str
    product: str
    reason: str
    company: str = ""
    url: str
    barcodes: list[str] = Field(default_factory=list)
    page_read: bool = False  # if not, its barcodes and company are unknown


class Notice(BaseModel):
    date: str
    title: str
    text: str = ""
    url: str


class Match(BaseModel):
    sku: str
    how: Literal["barcode", "name"]
    url: str


class Updates(BaseModel):
    read_on: str
    recalls: list[Recall]
    warnings: list[Notice]
    news: list[Notice]
    matches: list[Match] = Field(default_factory=list)  # our products that a recall may cover


def plain(text: str) -> str:
    """Text without Markdown marks, links or spare spaces."""
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    return " ".join(re.sub(r"\\(?=\W)|[*_]{1,3}(?=\S)|(?<=\S)[*_]{1,3}", "", text).split())


def from_html(page: str) -> str:
    """The parts of an FDA page we use, in the same Markdown form that Firecrawl returns."""
    page = re.sub(r"<(script|style|nav|header|footer)\b.*?</\1>", " ", page, flags=re.S | re.I)
    body = re.search(r"<main\b.*?</main>", page, re.S | re.I)
    page = re.sub(r"\s+", " ", body[0] if body else page)
    page = re.sub(
        r'<a\b[^>]*?href="([^"]+)"[^>]*>(.*?)</a>',
        lambda m: f"[{re.sub('<[^>]+>', ' ', m[2]).strip()}]({urljoin(FDA, m[1])})",
        page,
    )
    page = re.sub(
        r"<tr\b.*?</tr>",
        lambda m: "\n| " + " | ".join(
            " ".join(re.sub("<[^>]+>", " ", c).split())
            for c in re.findall(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", m[0])
        ) + " |\n",
        page,
    )  # fmt: skip
    page = re.sub(r"<h1\b[^>]*>", "\n\n# ", page)
    page = re.sub(r"<li\b[^>]*>", "\n\n- ", page)
    page = re.sub(r"</?(?:p|div|h\d|ul|ol|dt|dd|table|section)\b[^>]*>", "\n\n", page)
    text = html.unescape(re.sub(r"<[^>]+>", " ", page))
    lines = [" ".join(x.split()) for x in text.splitlines()]
    return "\n".join(x for x in lines if x).replace("\n", "\n\n") + f"\n\n{WHOLE}\n"


def iso(text: str) -> str:
    for form in ("%m/%d/%Y", "%m-%d-%Y", "%B %d, %Y"):
        try:
            return datetime.strptime(text, form).date().isoformat()  # noqa: DTZ007 - a date only
        except ValueError:
            continue
    raise UpdateError(f"Not a date: {text!r}")


def recall_rows(page: str) -> list[Recall]:
    """Every supplement recall in FDA's table. Raises if the table is not all there."""
    stated = re.search(r"Showing 1 to [\d,]+ of ([\d,]+) entries", page)
    lines = re.findall(r"^\| (\d\d/\d\d/\d{4} \|.*?) ?\|?\s*$", page, re.M)
    rows = [[c.strip() for c in re.split(r"(?<!\\)\|", line)] for line in lines]
    if not stated or int(stated[1].replace(",", "")) != len(rows):
        raise UpdateError(f"FDA's recall list is incomplete: read {len(rows)}, FDA says {stated}")
    return [
        Recall(
            date=iso(day), brand=plain(brand), product=plain(product), reason=plain(reason),
            url=url,
        )
        for day, link, product, kind, reason, *_ in rows
        for brand, url in _LINK.findall(link)
        if "supplement" in f"{kind} {product}".lower() and "pet food" not in kind.lower()
    ]  # fmt: skip


def barcodes(page: str) -> list[str]:
    """12 and 13 digit codes with a correct check digit, so phone and lot numbers are left out."""
    found = []
    for raw in re.findall(r"(?<![\d-])\d(?:[ -]?\d){11,12}(?![\d-])", page):
        code = re.sub(r"\D", "", raw)
        total = sum(int(c) * (3 if i % 2 == 0 else 1) for i, c in enumerate(code[-2::-1]))
        if (10 - total % 10) % 10 == int(code[-1]):
            found.append(code.lstrip("0"))
    return list(dict.fromkeys(found))


_HARM = re.compile(r" (?:may be harmful|contains? hidden|contains? undeclared)", re.I)


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]{2,}", text.lower())) - _COMMON


_COMMON = set(
    "dietary supplement supplements capsules capsule tablets tablet gummies softgels powder mg "
    "mcg ct oz count bottle bottles and the of in with for all lot lots select certain brand "
    "products product various inc llc organic".split()
)


def match(recalls: list[Recall], products: list[Supplement]) -> list[Match]:
    """Products a recall may cover: the same barcode, or the same brand and shared name words."""
    found = []
    for r in recalls:
        makers, label = _words(f"{r.brand} {r.company}"), _words(r.brand)
        for p in products:
            brand = _words(p.brand)
            shared = _words(p.name) - brand & _words(r.product) - brand
            if p.barcode.lstrip("0") in r.barcodes:
                found.append(Match(sku=p.sku, how="barcode", url=r.url))
            elif shared and brand and (brand <= makers or (label and label <= brand)):
                found.append(Match(sku=p.sku, how="name", url=r.url))
    return found


def reader(work: Path) -> Read:
    """Reads one page as Markdown. The second argument asks for the longer table."""
    from firecrawl import Firecrawl

    app = Firecrawl(api_key=os.environ.get("FIRECRAWL_API_KEY") or None)
    work.mkdir(parents=True, exist_ok=True)

    limited: list[bool] = []

    def direct(url: str, path: Path) -> str:
        """A simple page, straight from FDA. The recall search is built by script, so not that."""
        if url.startswith(f"{RECALLS}?"):
            raise LimitError("Firecrawl's limit is used up. Try later or set a key.")
        time.sleep(SECONDS_BETWEEN_CALLS)
        page = from_html(fetch(url).decode("utf-8", errors="replace"))
        path.write_text(page, encoding="utf-8")
        return page

    def read(url: str, long: bool = False) -> str:
        if not url.startswith(FDA):
            raise UpdateError(f"Not an FDA page: {url}")
        path = work / (re.sub(r"\W+", "_", url)[-150:] + ".md")
        if path.exists() and time.time() - path.stat().st_mtime < DAY:
            return path.read_text(encoding="utf-8")
        actions = [
            {"type": "wait", "milliseconds": 2500},
            {"type": "executeJavascript", "script": SHOW_100},
            {"type": "wait", "milliseconds": 5000},
        ]
        extra = {"actions": actions} if long else {}
        if limited:
            return direct(url, path)
        for attempt in range(3):
            try:
                page = app.scrape(
                    url, formats=["markdown"], only_main_content=True, proxy="basic",
                    timeout=60_000, **extra,
                )  # fmt: skip
                break
            except Exception as e:
                if "rate limit" in str(e).lower() or "insufficient credits" in str(e).lower():
                    limited.append(True)
                    return direct(url, path)
                if attempt == 2:
                    raise UpdateError(f"Could not read {url}: {e}") from e
                time.sleep(5 * (attempt + 1))
        if not page.markdown or (page.metadata and (page.metadata.status_code or 200) >= 400):
            raise UpdateError(f"Could not read {url}")
        path.write_text(page.markdown, encoding="utf-8")
        return page.markdown

    return read


def first_words(page: str) -> str:
    """The first full paragraph under the page's title."""
    for part in re.split(r"\n\s*\n", page.split("\n# ", 1)[-1].partition("\n")[2] or page):
        text = re.sub(r"^\[?\d\d-\d\d-\d{4}\]?\s*", "", plain(part))
        if len(text) > 100 and not part.startswith(("#", "!", "|", "-")):
            return text
    return ""


def warning_rows(page: str, since: date) -> list[Notice]:
    """Products FDA found hidden drugs in. Raises if the page may not reach back to ``since``."""
    found, oldest = [], date.max.isoformat()
    for line in re.findall(r"^\|.*\|\s*$", page, re.M):
        day, link = re.search(r"\| *(\d{1,2}/\d{1,2}/\d{4}) *\|", line), _LINK.search(line)
        if day and link:
            oldest = min(oldest, iso(day[1]))
            if iso(day[1]) >= since.isoformat():
                found.append(Notice(date=iso(day[1]), title=plain(link[1]), url=link[2]))
    stated = re.search(r"Showing 1 to ([\d,]+) of ([\d,]+) entries", page)
    whole = WHOLE in page or (stated and stated[1] == stated[2])
    if oldest == date.max.isoformat() or (oldest >= since.isoformat() and not whole):
        raise UpdateError("An FDA warning list is incomplete")
    return found


def news_links(page: str, since: date) -> list[Notice]:
    found = []
    for day, rest in re.findall(r"^- (\d{1,2}/\d{1,2}/\d{4}) ?-? ?(.*)$", page, re.M):
        link = _LINK.search(rest)
        if not link or iso(day) < since.isoformat() or not link[2].startswith(FDA):
            continue
        if re.search(r"supplement|dietary ingredient|\bNAC\b|vitamin|botanical", link[1], re.I):
            found.append(Notice(date=iso(day), title=plain(link[1]), url=link[2]))
    return found


def collect(read: Read, today: date) -> Updates:
    lists = [f"{RECALLS}?search_api_fulltext={q}" for q in ("dietary%20supplement", "supplement")]
    since = today - timedelta(days=WARNING_DAYS)
    with ThreadPoolExecutor(2) as pool:  # Firecrawl's free mode is small, so the lists go first
        rows = {r.url: r for page in pool.map(lambda u: read(u, True), lists)
                for r in recall_rows(page)}  # fmt: skip
        recalls = sorted(rows.values(), key=lambda r: r.date, reverse=True)
        pages = pool.map(lambda u: read(u, True), WARNINGS)
        listed = {n.url: n for page in pages for n in warning_rows(page, since)}
        warnings = sorted(listed.values(), key=lambda n: n.date, reverse=True)
        news = news_links(read(NEWS, False), today - timedelta(days=NEWS_DAYS))
    try:
        for n in news:
            n.text = first_words(read(n.url, False))
        for r in recalls:
            page = read(r.url, False)
            company = re.search(r"Company Name:\s*(.+?)(?:Brand Name:|\n|$)", page)
            r.company = plain(company[1]) if company else ""
            r.barcodes, r.page_read = barcodes(page), True
    except LimitError as e:
        print(e)
    return Updates(
        read_on=today.isoformat(), recalls=recalls, warnings=warnings, news=news,
        matches=match(recalls, get_inventory().products),
    )  # fmt: skip


@lru_cache(maxsize=1)
def get_updates() -> Updates | None:
    """The stored updates, or None if they were never collected."""
    if not FILE.exists():
        return None
    return Updates.model_validate_json(FILE.read_text(encoding="utf-8"))


def warned(text: str) -> Recall | Notice | None:
    """The FDA warning or recall for a product named in ``text``, if there is one."""
    updates, said = get_updates(), f" {' '.join(re.findall(r'[a-z0-9]+', text.lower()))} "
    for n in [*updates.warnings, *updates.recalls] if updates else []:
        name = n.product if isinstance(n, Recall) else _HARM.split(n.title)[0]
        name = " ".join(re.findall(r"[a-z0-9]+", name.lower()))
        if len(name) >= 5 and _words(name) and f" {name} " in said:
            return n
    return None


_PRETEND: ContextVar[frozenset[str]] = ContextVar("pretend_recalls", default=frozenset())


def held() -> set[str]:
    """SKUs a current recall may cover. They are not offered or sold until a person clears them."""
    updates = get_updates()
    return {m.sku for m in (updates.matches if updates else [])} | _PRETEND.get()


@contextmanager
def pretend_recall(skus: Iterable[str]) -> Iterator[None]:
    """For the simulation: treat these as recalled, in this task only. Real data is untouched."""
    token = _PRETEND.set(_PRETEND.get() | frozenset(skus))
    try:
        yield
    finally:
        _PRETEND.reset(token)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    found = collect(reader(parser.parse_args().work), date.today())
    FILE.write_text(json.dumps(found.model_dump(), indent=1, ensure_ascii=False), encoding="utf-8")
    counts = {k: len(getattr(found, k)) for k in ("recalls", "warnings", "news", "matches")}
    unread = sum(not r.page_read for r in found.recalls)
    print(f"Read on {found.read_on}: {counts}. Recall pages not read yet: {unread}")


if __name__ == "__main__":
    main()
