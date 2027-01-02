"""Collect official nutrition and supplement pages for the RAG and the graph. Run by hand.

    python -m src.supplements.sources_build list                  # every site, and what we may do
    python -m src.supplements.sources_build collect --work FOLDER  # read the open ones
    python -m src.supplements.sources_build build --work FOLDER    # make sources.sqlite
    python -m src.supplements.sources_build vectors                # needs SUPPLEMENT_OPENAI_API_KEY

`collect` opens only the sites marked `read` in sources.yaml, obeys robots.txt, waits between pages
and stops at a refusal. It sends no cookies and takes no sign-in. Pages already in the folder are
not read again, so use a new folder to refresh.

`build` cuts the pages into passages (for the RAG) and draws the links (for the graph):

    ingredient -does, amount, foods, short, lack, health, excess, interacts-> passage
    ingredient -interacts-> kind of medicine, with the sentence that says so
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
import xml.etree.ElementTree as ET
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path

import numpy as np

from src.supplements.graph import ingredients_in, nih_interactions, taking
from src.supplements.nutrition_text import sentences
from src.supplements.sources import DATABASE, Source, registry

AGENT = "supplement-catalog-builder/1.0"
WORDS = 130
ODS = "https://ods.od.nih.gov/api/"
GOV = "https://www.nutrition.gov"


# COVID-19 trials as they stood years ago, and two subjects this app always refers to a clinician.
SKIPPED = r"(?i)covid|pregnancy|mitochondrial"


class RefusedError(RuntimeError):
    """The registry or the site says no. Nothing tries another way in."""


class _SameHost(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        if urllib.parse.urlsplit(newurl).hostname != urllib.parse.urlsplit(req.full_url).hostname:
            raise RefusedError(f"{req.full_url} leads to another site")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": AGENT})
    with urllib.request.build_opener(_SameHost).open(request, timeout=40) as r:
        return r.read()


class Reader:
    """Reads one site, within its rules."""

    def __init__(
        self, source: Source, work: Path, fetch: Callable[[str], bytes] = _open,
        wait: Callable[[float], None] = time.sleep,
    ) -> None:  # fmt: skip
        if source.use != "read":
            raise RefusedError(f"{source.name} is for links only: {source.why}")
        self.source, self.work, self._fetch, self._wait = source, work / source.key, fetch, wait
        self.work.mkdir(parents=True, exist_ok=True)
        self._rules: urllib.robotparser.RobotFileParser | None = None

    def rules(self) -> urllib.robotparser.RobotFileParser:
        if self._rules is None:
            self._rules = urllib.robotparser.RobotFileParser()
            text = self._get(f"https://{self.source.hosts[0]}/robots.txt")
            self._rules.parse(text.decode("utf-8", "replace").splitlines())
        return self._rules

    def _get(self, url: str) -> bytes:
        try:
            return self._fetch(url)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 429, 451):
                raise RefusedError(f"{self.source.name} refused {url} ({e.code})") from e
            raise

    def read(self, url: str, name: str) -> str:
        saved = self.work / f"{re.sub(r'[^A-Za-z0-9-]+', '_', name)}.txt"
        if saved.exists():
            return saved.read_text(encoding="utf-8")
        part = urllib.parse.urlsplit(url)
        if part.scheme != "https" or part.hostname not in self.source.hosts:
            raise RefusedError(f"{url} is not on {self.source.name}")
        if not self.rules().can_fetch(AGENT, url):
            raise RefusedError(f"robots.txt does not allow {url}")
        self._wait(max(self.source.pause, float(self.rules().crawl_delay(AGENT) or 0)))
        text = self._get(url).decode("utf-8-sig", "replace")
        saved.write_text(text, encoding="utf-8")
        return text


# ---- Pages into blocks ---------------------------------------------------------------------------


@dataclass
class Block:
    """One paragraph or list item, with the headings above it."""

    tag: str
    text: str
    above: tuple[str, ...] = ()
    links: list[str] = field(default_factory=list)


class _Blocks(HTMLParser):
    HEADS, KEEP = ("h1", "h2", "h3", "h4"), ("p", "li")
    DROP = ("script", "style", "table", "nav", "header", "footer", "sup")

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[Block] = []
        self._heads: dict[str, str] = {}
        self._dropped, self._tag, self._text = 0, "", ""
        self._links: list[str] = []

    def _flush(self) -> None:
        text = re.sub(r"\s+", " ", self._text).strip()
        if text and self._tag in self.HEADS:
            n = self.HEADS.index(self._tag)
            self._heads = {h: t for h, t in self._heads.items() if self.HEADS.index(h) < n}
            self._heads[self._tag] = text
        elif text:
            self.out.append(Block(self._tag, text, tuple(self._heads.values()), self._links))
        self._text, self._links = "", []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.DROP:
            self._dropped += 1
        elif tag in self.HEADS + self.KEEP:
            self._flush()
            self._tag = tag
        elif tag == "a" and (to := dict(attrs).get("href")):
            self._links.append(to)
        elif tag == "br":
            self._text += " "

    def handle_endtag(self, tag: str) -> None:
        if tag in self.DROP:
            self._dropped = max(0, self._dropped - 1)
        elif tag in self.HEADS + self.KEEP:
            self._flush()
            self._tag = ""

    def handle_data(self, data: str) -> None:
        if not self._dropped:
            self._text += data


def blocks(page: str) -> list[Block]:
    parser = _Blocks()
    parser.feed(page)
    parser.close()
    parser._flush()
    return parser.out


# ---- The two open sites --------------------------------------------------------------------------


@dataclass
class Page:
    source: str
    title: str
    url: str
    reviewed: str
    reader: str  # who it is written for
    blocks: list[Block]


def read_ods(reader: Reader) -> list[Page]:
    """Every English fact sheet in NIH's list. English only, because the finder answers in it."""
    listing = reader.read(ODS, "list")
    found = re.findall(r'href="[^"]*resourcename=([^&"]+)&(?:amp;)?readinglevel=([^&"]+)', listing)
    out: dict[str, Page] = {}
    for name, level in dict.fromkeys(found):
        if level not in ("Consumer", "Health Professional") or re.search(SKIPPED, name):
            continue
        query = urllib.parse.urlencode(
            {"resourcename": name, "readinglevel": level, "outputformat": "XML"},
            quote_via=urllib.parse.quote,
        )
        try:
            page = ods_page(reader.read(f"{ODS}?{query}", f"{name}-{level}"), level)
        except ET.ParseError:
            print(f"skipped {name} ({level}): not a fact sheet")
            continue
        if page:
            out[page.url] = page
    return list(out.values())


def ods_page(text: str, level: str) -> Page | None:
    sheet = {c.tag.rsplit("}", 1)[-1]: c.text or "" for c in ET.fromstring(text)}
    if not sheet.get("Content") or sheet.get("LanguageCode", "en") != "en":
        return None
    return Page("nih_ods", html.unescape(sheet["Title"]).strip(), sheet["URL"].replace(":443", ""),
                sheet.get("Reviewed", ""), level, blocks(sheet["Content"]))  # fmt: skip


def read_gov(reader: Reader) -> list[Page]:
    """The dietitians' answers, and the topic pages, which point to other government pages."""
    out = [gov_answers(reader.read(f"{GOV}/expert-q-a", "expert-q-a"))]
    todo, seen = ["/topics"], {"/topics"}
    while todo:
        path = todo.pop(0)
        text = reader.read(GOV + path, path.strip("/"))
        for to in re.findall(r'href="(/topics/[a-z0-9/-]+)"', text):
            if to not in seen:
                seen.add(to)
                todo.append(to)
        out.append(gov_topic(text, GOV + path))
    return [p for p in out if p.blocks and not re.search(SKIPPED, p.title)]


def _main(text: str) -> str:
    found = re.search(r"(?is)<main\b.*?</main>", text)
    return found[0] if found else ""


def gov_answers(text: str) -> Page:
    rows = [b for b in blocks(_main(text)) if len(b.above) > 1 and b.above[-1].strip()]
    return Page("nutrition_gov", "Expert Questions and Answers", f"{GOV}/expert-q-a", "",
                "Consumer", rows)  # fmt: skip


def gov_topic(text: str, url: str) -> Page:
    """One block for each page the topic points to: its name, its description and its address."""
    rows = []
    title = re.search(r"(?is)<h1[^>]*>(.*?)</h1>", text)
    for item in re.findall(r'(?is)<li class="usa-collection__item">(.*?)</ul>', _main(text)):
        head = re.search(r'(?is)<a href="(https://[^"]+)"[^>]*>(.*?)</a>', item)
        about = re.search(r"(?is)__description.*?<p>(.*?)</p>", item)
        if head and about:
            name, says = (_plain(x) for x in (head[2], about[1]))
            rows.append(Block("link", says, (name,), [html.unescape(head[1])]))
    return Page("nutrition_gov", _plain(title[1]) if title else url, url, "", "Consumer", rows)


def _plain(text: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text))).strip()


READERS = {"nih_ods": read_ods, "nutrition_gov": read_gov}


# ---- Blocks into passages and links --------------------------------------------------------------

# What a section is about, by its heading. The first match wins.
KINDS = (
    ("skip", r"find out more|healthful (?:eating|diets?)|^disclaimer|^references|^introduction to|"
             r"assessing|table of contents"),
    ("interacts", r"interact"),
    ("excess", r"harmful|excessive|\bsafe\b|safety|health risks"),
    ("short", r"groups at risk|getting enough"),
    ("lack", r"don.t get enough|deficiency"),
    ("amount", r"how much|recommended intakes|intakes and status"),
    ("foods", r"^what foods|^sources of|^food$"),
    ("health", r"effects of .* on health|and health\b|does .* work|efficacy|help|"
               r"clinical studies|symptoms"),
    ("does", r"what (?:is|are) .*do|^introduction|^overview"),
)  # fmt: skip


def kind_of(above: tuple[str, ...]) -> str:
    """Nearest heading first, so "Food" under "Sources" is foods."""
    for heading in reversed(above):
        low = heading.lower().replace("’", "'")
        for kind, words in KINDS:
            if re.search(words, low):
                return kind
    return "other"


_NOTES = re.compile(r"\s*\[\d[\d,\s–-]*\]")  # NIH's reference numbers


@dataclass
class Passage:
    kind: str
    section: str
    text: str
    url: str


def passages(page: Page) -> list[Passage]:
    """Blocks joined to about 130 words, never across headings. A sentence is never cut."""
    out: list[Passage] = []
    last: tuple[str, ...] | None = None
    for b in page.blocks:
        text = _NOTES.sub("", b.text).strip()
        kind = "link" if b.tag == "link" else kind_of(b.above)
        if kind == "skip" or text.endswith(":") or not re.search(r"[a-z]{3}", text):
            continue
        if text.startswith(("Tell your doctor", "However, it’s always important to tell")):
            continue  # the same advice closes every sheet
        if b.tag == "li" and text[-1] not in ".!?":
            text += "."  # or the next item would run into it
        where = b.links[0] if b.tag == "link" else page.url
        section = " / ".join(b.above)
        for s in [text] if b.tag in ("li", "link") else sentences(text):
            same = last == b.above and out and b.tag != "link"
            if same and len(out[-1].text.split()) + len(s.split()) <= WORDS:
                out[-1].text += f" {s}"
            else:
                out.append(Passage(kind, section, s, where))
            last = b.above
    return [p for p in out if len(p.text.split()) >= 6]


def about(page: Page, passage: Passage) -> list[str]:
    """The ingredients a passage is about: the fact sheet's own, or those a heading names."""
    return ingredients_in(page.title.lower()) or ingredients_in(passage.section.lower())


# "used to treat thyroid cancer" says what a medicine is for. It doesn't name a cancer medicine.
_PURPOSE = re.compile(
    r"\b(?:used|taken|prescribed|made) (?:\w+ )?(?:to|for|in|from)\b[^.]*|\bto treat\b[^.]*|"
    r"\(used [^)]*\)|(?:\w+ )?(?:disease|assays?)\b[^.]*|\w*(?:thyroidism|parathyroid\w*)", re.I,
)  # fmt: skip


def interactions(text: str, key: str) -> dict[str, str]:
    """Kinds of medicine named in the same sentence as the ingredient, with that sentence."""
    found: dict[str, str] = {}
    for s in sentences(text):
        if key not in ingredients_in(s.lower()):
            continue
        for group in taking(_PURPOSE.sub(" ", s)):
            found.setdefault(group, s)
    return found


SCHEMA = """
CREATE TABLE about (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE page (id INTEGER PRIMARY KEY, source TEXT NOT NULL, title TEXT NOT NULL,
  url TEXT NOT NULL, reviewed TEXT NOT NULL, reader TEXT NOT NULL);
CREATE TABLE passage (id INTEGER PRIMARY KEY, page INTEGER NOT NULL REFERENCES page,
  kind TEXT NOT NULL, section TEXT NOT NULL, text TEXT NOT NULL, url TEXT NOT NULL);
CREATE TABLE link (of_ TEXT NOT NULL, kind TEXT NOT NULL, to_ TEXT NOT NULL,
  passage INTEGER NOT NULL REFERENCES passage, quote TEXT NOT NULL);
CREATE INDEX link_of ON link (of_, kind);
CREATE VIRTUAL TABLE passage_words USING fts5 (text, section, title, content='',
  tokenize='porter');
CREATE TABLE vector (passage INTEGER PRIMARY KEY, data BLOB NOT NULL);
"""


def unproved(pages: list[Page]) -> list[str]:
    """Reviewed interactions whose quote is not on its NIH page, word for word."""
    said = {p.url.rstrip("/").lower(): " ".join(b.text for b in p.blocks) for p in pages}
    return [
        f"{key} and {group}: not on {x.url}"
        for key, rows in nih_interactions().items()
        for group, x in rows.items()
        if x.quote not in said.get(x.url.rstrip("/").lower(), "")
    ]


def write(pages: list[Page], read_on: str, out: Path = DATABASE) -> dict[str, int]:
    """Make the database. Vectors of passages that did not change are kept."""
    kept: dict[str, bytes] = {}
    if out.exists():
        with closing(sqlite3.connect(out)) as db:
            kept = dict(db.execute(
                "SELECT g.title || p.section || p.text, v.data FROM passage p "
                "JOIN vector v ON v.passage = p.id JOIN page g ON g.id = p.page"))  # fmt: skip
    draft = out.with_suffix(".building")
    draft.unlink(missing_ok=True)
    n = links = 0
    with closing(sqlite3.connect(draft)) as db, db:
        db.executescript(SCHEMA)
        db.execute("INSERT INTO about VALUES ('read_on', ?)", (read_on,))
        for i, page in enumerate(pages, 1):
            row = (i, page.source, page.title, page.url, page.reviewed, page.reader)
            db.execute("INSERT INTO page VALUES (?,?,?,?,?,?)", row)
            for p in passages(page):
                n += 1
                db.execute("INSERT INTO passage VALUES (?,?,?,?,?,?)",
                           (n, i, p.kind, p.section, p.text, p.url))  # fmt: skip
                db.execute("INSERT INTO passage_words (rowid, text, section, title) "
                           "VALUES (?,?,?,?)", (n, p.text, p.section, page.title))  # fmt: skip
                if data := kept.get(page.title + p.section + p.text):
                    db.execute("INSERT INTO vector VALUES (?, ?)", (n, data))
                for key in about(page, p):
                    rows = [(key, p.kind, "", n, "")]
                    if p.kind == "interacts":
                        rows += [(key, "interacts", group, n, quote)
                                 for group, quote in interactions(p.text, key).items()]  # fmt: skip
                    db.executemany("INSERT INTO link VALUES (?,?,?,?,?)", rows)
                    links += len(rows)
    draft.replace(out)
    return {"pages": len(pages), "passages": n, "links": links}


def save_vectors(path: Path = DATABASE) -> int:
    """Embed the passages that have no vector yet."""
    from src.supplements.finder import embed

    with closing(sqlite3.connect(path)) as db, db:
        rows = db.execute(
            "SELECT p.id, g.title, p.section, p.text FROM passage p JOIN page g ON g.id = p.page "
            "WHERE p.id NOT IN (SELECT passage FROM vector) ORDER BY p.id"
        ).fetchall()
        if rows:
            matrix = embed([f"{t}. {s}. {x}" for _, t, s, x in rows]).astype(np.float16)
            stored = [(r[0], v.tobytes()) for r, v in zip(rows, matrix, strict=True)]
            db.executemany("INSERT INTO vector VALUES (?, ?)", stored)
    return len(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("step", choices=["list", "collect", "build", "vectors"])
    parser.add_argument("--work", type=Path)
    parser.add_argument("--only", choices=list(READERS))
    args = parser.parse_args()
    if args.step == "list":
        for s in registry().values():
            print(f"{s.use:5} {s.name}: {s.why}")
    elif args.step == "vectors":
        from dotenv import load_dotenv

        load_dotenv()
        if not os.environ.get("SUPPLEMENT_OPENAI_API_KEY"):
            raise SystemExit("Set SUPPLEMENT_OPENAI_API_KEY first.")
        print(save_vectors(), "passages embedded")
    else:
        if not args.work:
            parser.error("--work FOLDER is needed")
        day, pages = args.work / "read_on.json", []
        args.work.mkdir(parents=True, exist_ok=True)
        if not day.exists():
            day.write_text(json.dumps(time.strftime("%Y-%m-%d")), encoding="utf-8")
        for key in [args.only] if args.only else READERS:
            found = READERS[key](Reader(registry()[key], args.work))
            print(f"{registry()[key].name}: {len(found)} pages")
            pages += found
        if args.step == "build" and not args.only:
            if wrong := unproved(pages):
                raise SystemExit("\n".join(wrong))
            print(write(pages, json.loads(day.read_text(encoding="utf-8"))))


if __name__ == "__main__":
    main()
