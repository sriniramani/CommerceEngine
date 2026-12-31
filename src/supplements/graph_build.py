"""Build the supplement graph from iDISK 2.0 and PubMed. Run it by hand; the app never does.

    python -m src.supplements.graph_build links --idisk FOLDER
    python -m src.supplements.graph_build studies --work FOLDER
    python -m src.supplements.graph_build vectors          # needs SUPPLEMENT_OPENAI_API_KEY

`links` reads seven tables of iDISK 2.0 (https://github.com/houyurain/iDISK2.0): which medicines an
ingredient is listed as interacting with, and which side effects were reported. The descriptions
in iDISK are the text of Memorial Sloan Kettering's pages, so they are read here to tell a finding
in people from one in a dish, and then dropped. Only names and links are stored.

`studies` asks PubMed for trials and reviews published since 2015 with the ingredient in the title.
It keeps the reference and one sentence of the conclusion, word for word, cut at 320 characters.
Retracted papers are left out.

`graph.yaml` says how names are joined. No model takes part in any step.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from collections.abc import Iterable
from pathlib import Path
from urllib.parse import quote_plus, urlencode

from src.supplements.build import SECONDS_BETWEEN_CALLS, fetch
from src.supplements.graph import (
    GRAPH_FILE,
    STUDIES_FILE,
    Link,
    Links,
    Result,
    Studies,
    Study,
    names,
    result_of,
    settings,
    topics_in,
)

FIRST_YEAR, PER_INGREDIENT, LONGEST = 2015, 60, 320
PUBMED = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"
KINDS = {
    "Meta-Analysis": "meta-analysis",
    "Systematic Review": "systematic review",
    "Randomized Controlled Trial": "randomized trial",
}
_IN_PEOPLE = re.compile(
    r"\b(?:patients?|humans?|volunteers|case (?:report|of|series)|cases|clinical (?:trial|stud)|"
    r"women|men|subjects|was reported|were reported|participants)\b",
    re.I,
)
_IN_LAB = re.compile(
    r"in vitro|animal|\brats?\b|\bmice\b|\bmouse\b|murine|preclinical|laboratory|theoretical", re.I
)


# ---- iDISK ------------------------------------------------------------------------------------


def _table(folder: Path, name: str) -> list[dict[str, str]]:
    csv.field_size_limit(sys.maxsize if sys.maxsize < 2**31 else 2**31 - 1)
    with (folder / f"{name}.csv").open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def _plain(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", name.lower().replace("’", "'")).strip()


def basis(description: str) -> str:
    """What an interaction rests on, as far as the source says: people, lab, or "" (not said)."""
    if _IN_PEOPLE.search(description):
        return "people"
    return "lab" if _IN_LAB.search(description) else ""


def match_ingredients(folder: Path) -> dict[str, list[str]]:
    """iDISK numbers for each of our ingredients. A whole name has to match."""
    linked = {r["DSI"] for t in ("dsi_d", "dsi_dis", "dsi_ss") for r in _table(folder, t)}
    known: dict[str, set[str]] = defaultdict(set)
    for row in _table(folder, "DSI"):
        if row["iDISK_ID"] in linked:
            for column in ("Name", "MSKCC_Name"):
                for name in row[column].split("|"):
                    known[_plain(name)].add(row["iDISK_ID"])
    other, found = settings().idisk, {}
    for key, (name, match) in names().items():
        wanted = other.get(key) or (settings().more[key].idisk if key in settings().more else "")
        for option in [wanted, name, *match]:
            if option and (ids := known.get(_plain(option))):
                found[key] = sorted(ids)
                break
    return found


def build_links(folder: Path) -> Links:
    ours = match_ingredients(folder)
    by_id = defaultdict(list)
    for key, ids in ours.items():
        for i in ids:
            by_id[i].append(key)
    config, left = settings(), Counter()
    group = {n: g for g, m in config.medicines.items() for n in m.idisk}
    need = {n: p for p, listed in config.listed_for.items() for n in listed}

    drugs = {r["iDISK_ID"]: r["Name"] for r in _table(folder, "D")}
    if stray := set(group) - set(drugs.values()):
        raise SystemExit(f"graph.yaml names medicines iDISK doesn't have: {sorted(stray)}")
    medicines: dict[tuple[str, str], Link] = {}
    for row in _table(folder, "dsi_d"):
        name = drugs[row["D"]]
        for key in by_id.get(row["DSI"], ()):
            if name not in group:
                left[f"medicine: {name}"] += 1
                continue
            link = medicines.setdefault((key, group[name]), Link(of=key, to=group[name]))
            link.named = sorted({*link.named, name}, key=str.lower)
            now = basis(row["Source_Description"])
            link.basis = "people" if "people" in (now, link.basis) else link.basis or now

    signs = {r["iDISK_ID"]: r["Name"] for r in _table(folder, "SS")}
    effects: dict[tuple[str, str], Link] = {}
    for row in _table(folder, "dsi_ss"):
        name = signs[row["SS"]]
        hit = [
            k for k, e in config.effects.items()
            if not name.lower().startswith("no ") and re.search(e.idisk, name, re.I)
        ]  # fmt: skip
        for key in by_id.get(row["DSI"], ()):
            if not hit:
                left[f"effect: {name}"] += 1
            for effect in hit:
                effects.setdefault((key, effect), Link(of=key, to=effect))

    diseases = {r["iDISK_ID"]: r["Name"] for r in _table(folder, "Dis")}
    listed: dict[tuple[str, str], Link] = {}
    for row in _table(folder, "dsi_dis"):
        name = diseases[row["Dis"]]
        for key in by_id.get(row["DSI"], ()):
            if name in need:
                listed.setdefault((key, need[name]), Link(of=key, to=need[name]))
            else:
                left[f"disease: {name}"] += 1

    def tidy(rows: dict[tuple[str, str], Link]) -> list[Link]:
        return [rows[k] for k in sorted(rows)]

    print(f"{len(ours)} of {len(names())} ingredients found in iDISK")
    print("not found:", ", ".join(k for k in names() if k not in ours))
    print("left out:", dict(left.most_common(25)))
    return Links(
        idisk=ours, medicines=tidy(medicines), effects=tidy(effects), listed_for=tidy(listed)
    )


# ---- PubMed -----------------------------------------------------------------------------------


def _ask(tool: str, folder: Path, name: str, **fields: str) -> str:
    """One PubMed call, kept in the folder so a second run doesn't ask again."""
    path = folder / name
    if not path.exists():
        time.sleep(SECONDS_BETWEEN_CALLS)  # PubMed allows three calls a second
        path.write_bytes(fetch(f"{PUBMED}{tool}.fcgi?{urlencode(fields, quote_via=quote_plus)}"))
    return path.read_text(encoding="utf-8")


def _question(match: Iterable[str]) -> str:
    title = " OR ".join(f'"{m}"[Title]' for m in match)
    kind = " OR ".join(f'"{k}"[Publication Type]' for k in KINDS)
    return (
        f"({title}) AND ({kind}) AND {FIRST_YEAR}:3000[Date - Publication] AND english[Language] "
        'AND hasabstract NOT "Retracted Publication"[Publication Type] '
        'NOT "Retraction of Publication"[Publication Type]'
    )


def _text(node: ET.Element | None) -> str:
    return re.sub(r"\s+", " ", "".join(node.itertext())).strip() if node is not None else ""


def sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[a-z0-9)\]%][.!?])\s+(?=[A-Z])", text)
    out: list[str] = []
    for part in parts:  # "vs.", "e.g." and "et al." don't end a sentence
        if out and re.search(r"\b(?:vs|e\.g|i\.e|al|approx|ca|spp|subsp|cf|no)\.$", out[-1], re.I):
            out[-1] += f" {part}"
        else:
            out.append(part)
    return [s.strip() for s in out if s.strip()]


def conclusion(parts: list[tuple[str, str]]) -> list[str]:
    """The sentences that state the finding: the part headed "conclusion", or the last three."""
    for label, text in parts:
        if re.search(r"conclu|interpretation", label, re.I):
            return sentences(text)
    said = sentences(" ".join(t for _, t in parts))
    said = [s for s in said if not re.search(r"registration|registered|PROSPERO|NCT\d", s, re.I)]
    for n, s in enumerate(said):
        if n and re.match(
            r"(?:in )?conclusions?\b|(?:overall|taken together|in summary)\b", s, re.I
        ):
            return said[n:]
    return said[-3:]


_AIMS = re.compile(
    r"\b(?:aim(?:ed|s)?|objective|purpose|we (?:sought|investigated)|protocol)\b|"
    r"^(?:further|future|more|additional|larger)\b|(?:should|must) be (?:conducted|performed)",
    re.I,
)


def quote_from(said: list[str], match: list[str]) -> str:
    """The sentence that best states a result for this ingredient. "" if none does."""
    best, top = "", 0
    for n, s in enumerate(said):
        if len(s) > LONGEST or len(s) < 40 or _AIMS.search(s):
            continue
        if _NOT_TAKEN.search(s) or not (
            named_in(s, match) or re.search(r"\bsupplement\w*|\bextract\b", s, re.I)
        ):
            continue  # a result that names something else may not be about this ingredient
        points = 3 if result_of(s) != "unclear" else 0
        points += 2 if named_in(s, match) else 0
        points += 1 if topics_in(s) else 0
        points += 1 if n == 0 else 0
        if points > top:
            best, top = s, points
    return best if top >= 3 else ""


# Studies of something other than swallowing the ingredient.
_NOT_TAKEN = re.compile(
    r"\b(?:topical\w*|creams?|ointments?|gels?|lotions?|sunscreens?|serums?(?= (?:for|on) )|"
    r"inject\w*|intra(?:ven|mus|art|per|vit|der|the|nas|vag|cor)\w*|infusions?|parenteral|fillers?|"
    r"gargl\w*|mouth ?wash\w*|mouth ?rins\w*|toothpaste|dentifrice|chewing gums?|eye ?drops?|"
    r"aroma\w*|inhal\w*|massage|suppositor\w*|vaginal|dressings?|patch(?:es)?|iontophoresis|"
    r"scaffolds?|membranes?|implants?|sutures?|graft\w*|shampoo|nanofib\w*|bandages?|spray)\b",
    re.I,
)


def read_article(node: ET.Element) -> dict | None:
    article = node.find("MedlineCitation/Article")
    if article is None:
        return None
    types = [_text(t) for t in article.findall("PublicationTypeList/PublicationType")]
    if any("Retract" in t or "Protocol" in t for t in types):
        return None
    title = _text(article.find("ArticleTitle")).strip("[].") + "."
    if re.search(r"\bprotocol\b|\bretract|\b(?:rats?|mice|broilers?|pigs?|cows?|dogs?|chickens?|"
                 r"calves|poultry|sheep|horses?|goats?|piglets?|lambs?|ewes?|steers|heifers?|hens?|"
                 r"fish(?! oil)|"
                 r"animal models?)\b", title, re.I):  # fmt: skip
        return None
    if _NOT_TAKEN.search(title):
        return None
    dates = article.findall("Journal/JournalIssue/PubDate") + article.findall("ArticleDate")
    years = re.findall(r"(?<!\d)20\d\d", " ".join(_text(d) for d in dates))
    parts = [(a.get("Label") or "", _text(a)) for a in article.findall("Abstract/AbstractText")]
    kind = next((v for k, v in KINDS.items() if k in types), "")
    if not (years and parts and kind):
        return None
    return {
        "pmid": _text(node.find("MedlineCitation/PMID")),
        "title": title,
        "journal": _text(article.find("Journal/ISOAbbreviation")),
        "year": int(years[0]),
        "kind": kind,
        "said": conclusion(parts),
    }


def build_studies(work: Path) -> Studies:
    work.mkdir(parents=True, exist_ok=True)
    wanted: dict[str, None] = {}
    totals: dict[str, int] = {}
    for key, (_, match) in names().items():
        reply = json.loads(
            _ask("esearch", work, f"search-{key}.json", db="pubmed", retmode="json",
                 sort="relevance", retmax=str(PER_INGREDIENT), term=_question(match))
        )["esearchresult"]  # fmt: skip
        totals[key] = int(reply["count"])
        wanted.update(dict.fromkeys(reply["idlist"]))
    pmids = sorted(wanted, key=int)
    rows: dict[str, Study] = {}
    dropped = Counter()
    for start in range(0, len(pmids), 200):
        batch = pmids[start : start + 200]
        text = _ask("efetch", work, f"batch-{batch[0]}-{batch[-1]}-{len(batch)}.xml",
                    db="pubmed", retmode="xml", id=",".join(batch))  # fmt: skip
        for node in ET.fromstring(text).findall("PubmedArticle"):
            row = read_article(node)
            if row is None:
                dropped["not usable"] += 1
                continue
            title = row["title"]
            about = [k for k, (_, m) in names().items() if named_in(title, m)]
            match = [m for k in about for m in names()[k][1]]
            quote = quote_from(row.pop("said"), match) if about else ""
            topics = topics_in(f"{title} {quote}")
            if not (about and quote and topics):
                dropped["no ingredient" if not about else "no quote" if not quote else "topic"] += 1
                continue
            result: Result = result_of(quote)
            study = Study(**row, ingredients=about, topics=topics, quote=quote, result=result)
            rows[study.pmid] = study
    print(f"{len(rows)} studies kept of {len(pmids)}; left out: {dict(dropped)}")
    print("results:", dict(Counter(s.result for s in rows.values())))
    held = Counter(k for s in rows.values() for k in s.ingredients)
    print("few studies:", {k: held[k] for k in names() if held[k] < 3})
    years = [s.year for s in rows.values()]
    return Studies(
        years=(min(years), max(years)), found=totals,
        studies=sorted(rows.values(), key=lambda s: int(s.pmid)),
    )  # fmt: skip


def named_in(text: str, match: list[str]) -> bool:
    text = text.lower().replace("’", "'")
    return any(
        re.search(rf"(?<![a-z0-9]){re.escape(m.lower())}s?(?![a-z0-9])", text) for m in match
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("step", choices=["links", "studies", "vectors"])
    parser.add_argument("--idisk", type=Path)
    parser.add_argument("--work", type=Path)
    args = parser.parse_args()
    if args.step == "links":
        built = build_links(args.idisk)
        GRAPH_FILE.write_text(built.model_dump_json(indent=1) + "\n", encoding="utf-8")
        print(len(built.medicines), len(built.effects), len(built.listed_for), "links")
    elif args.step == "studies":
        found = build_studies(args.work)
        STUDIES_FILE.write_text(found.model_dump_json(indent=0) + "\n", encoding="utf-8")
    else:
        from dotenv import load_dotenv

        load_dotenv()
        if not os.environ.get("SUPPLEMENT_OPENAI_API_KEY"):
            raise SystemExit("Set SUPPLEMENT_OPENAI_API_KEY first.")
        from src.supplements.evidence import save_vectors

        print(save_vectors(), "studies embedded")


if __name__ == "__main__":
    main()
