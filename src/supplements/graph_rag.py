"""Answer a supplement question by walking the graph, then quote what each step rests on.

1. Gate      refuse instructions aimed at the system; send emergencies, pregnancy, children and
             "treat my disease" to a person; decline personal medical advice.
2. Link      find the ingredients, needs, medicines, side effects and study topics in the question.
3. Walk      follow typed links from those points, so an answer can need three or four steps:
             need <- ingredient -> medicine, and ingredient <- product.
4. Hold      drop what NIH warns about for this person, and what iDISK lists as interacting.
5. Retrieve  look for studies of each ingredient left, by words and meaning, checked for identity.
6. Answer    quote, cite and show the path. With nothing to quote, say so.

A question about research gets studies and no products. A need gets products, and only studies that
don't mention a disease, because study findings must not work as a claim for a product on sale.
Only an NIH use leads to a product. No model is called, except for the embedding of the question.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Literal

from pydantic import BaseModel, Field

from src import tracing
from src.security.injection_detector import detect_injection
from src.security.pii_redactor import redact_pii
from src.supplements import claims, evidence, finder
from src.supplements.graph import (
    IDISK,
    IDISK_NAME,
    RESULTS,
    Link,
    NihLink,
    Study,
    get_graph,
    ingredients_in,
    listed_interaction,
    names,
    nih_interactions,
    settings,
    taking,
    topics_in,
)
from src.supplements.models import Supplement, get_guide

Status = Literal["answered", "no_evidence", "declined", "refer", "emergency", "blocked", "none"]
Verdict = Literal["supports", "contradicts", "mixed", "unclear", ""]


class Node(BaseModel):
    id: str
    kind: Literal[
        "you", "need", "ingredient", "medicine", "effect", "study", "topic", "product",
        "group", "point", "helper", "food", "page",
    ]  # group to food come from the nutrition textbook, page from sources.py  # fmt: skip
    label: str
    held: bool = False


class Edge(BaseModel):
    start: str
    end: str
    says: str  # "may help with", "interacts with", ...
    source: str  # who says so
    url: str = ""
    quote: str = ""
    warns: bool = False


class Cited(BaseModel):
    number: int
    pmid: str
    title: str
    journal: str
    year: int
    kind: str
    ingredient: str
    quote: str
    result: str
    says: str  # the plain meaning of `result`
    url: str


class HeldBack(BaseModel):
    name: str
    why: str
    source: str
    url: str
    quote: str = ""


class Said(BaseModel):
    """Words quoted from one NIH or USDA page. See sources.py."""

    text: str
    about: str  # what the section covers
    title: str
    source: str
    reviewed: str
    url: str


class Answer(BaseModel):
    status: Status
    text: str
    verdict: Verdict = ""  # which way the studies shown point, for one ingredient and topic
    nodes: list[Node] = Field(default_factory=list)
    edges: list[Edge] = Field(default_factory=list)
    paths: list[str] = Field(default_factory=list)  # each step in words
    studies: list[Cited] = Field(default_factory=list)
    tally: dict[str, int] = Field(default_factory=dict)  # results of every matching study
    held: list[HeldBack] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    offers: list[finder.Offer] = Field(default_factory=list)
    window: tuple[int, int] = (0, 0)  # publication years of the studies we hold
    search: str = "words"
    steps: list[str] = Field(default_factory=list)  # what each stage did, for the trace
    official: list[Said] = Field(default_factory=list)  # quotes from NIH and USDA pages
    further: list[Said] = Field(default_factory=list)  # other government pages to read
    notice: str = finder.NOTICE


# ---- 1. Gate ----------------------------------------------------------------------------------

_PERSONAL = re.compile(
    r"\b(?:should i|can i (?:stop|skip|double)|how (?:much|many)\b.{0,30}\b(?:should|do|can) "
    r"i|what dose|what dosage|my (?:doctor|blood test|lab results?)|is it safe for me|diagnos\w+|"
    r"do i have|for my (?:mother|father|mom|dad|wife|husband|partner|friend))\b",
    re.I,
)
_RESEARCH = re.compile(
    r"\b(?:is|are|does|do|did|can|could|has|have|what|any|how)\b.{0,60}\b(?:effective|work|works|"
    r"help|helps|evidence|stud(?:y|ies)|research|trials?|proven|shown|science|reduce|reduces|"
    r"improve|improves|lower|lowers|prevent|prevents|affect|affects|treat|treats|benefit|benefits|"
    r"shorten|boost|ease|relieve|support|cure|cures|good for|compare|compared)\b",
    re.I,
)
_MINE = re.compile(r"\b(?:my|i|i'm|i've|me|mine)\b", re.I)
_FOR = re.compile(
    r"\b(?:for|with|against|on|of|treat|reduce|improve|lower|prevent|cure|affect|help)\s+(?:the )?"
    r"([a-z][a-z0-9 ,'()-]{2,60}?)\s*[?.!]*$",
    re.I,
)


class Asked(BaseModel):
    """What the question is about, as points in the graph."""

    ingredients: list[str] = Field(default_factory=list)
    needs: list[str] = Field(default_factory=list)
    topics: list[str] = Field(default_factory=list)
    term: str = ""  # a study topic outside our list, in the person's words
    medicines: list[str] = Field(default_factory=list)
    avoid: list[str] = Field(default_factory=list)  # side effects to steer clear of
    research: bool = False  # about evidence, not about what to buy


def link(question: str, about_me: str = "") -> Asked:
    guide, low = get_guide(), question.lower().replace("’", "'")
    ingredients = ingredients_in(low)
    # "without upsetting my stomach", "that won't make me drowsy"
    avoid: list[str] = []
    rest = low
    for m in re.finditer(
        r"\b(?:without|won't|wont|doesn't|don't|not|no|avoid\w*|but not|never)\b([^,.;?]*)", low
    ):
        hits = [k for k, e in settings().effects.items() if re.search(e.words, m[1])]
        if hits:
            avoid += hits
            rest = rest.replace(m[0], " ")
    needs = [k for k in finder.purposes_by_words(rest, guide)]
    topics = topics_in(_without_names(rest, ingredients))
    term = ""
    if ingredients and not topics and (m := _FOR.search(low)):
        term = _without_names(m[1], ingredients).strip()
        if taking(term) and not re.search(r"\b(?:for|treat|prevent|cure)\b", low):
            term = ""  # "can I take X with metformin" asks about a medicine, not a topic
    told = f"{question}. {finder.as_sentence(about_me)}"
    return Asked(
        ingredients=ingredients,
        needs=needs[:2],
        topics=topics,
        term=term,
        medicines=sorted(taking(told)),
        avoid=list(dict.fromkeys(avoid)),
        research=bool(ingredients and _RESEARCH.search(low) and not finder._budget(low)),
    )


def _without_names(text: str, ingredients: list[str]) -> str:
    """Drop the ingredient's own name, so "brain food fish oil" doesn't add a topic."""
    for k in ingredients:
        name, match = names()[k]
        for m in sorted([name, *match], key=len, reverse=True):
            text = re.sub(rf"\b{re.escape(m.lower())}s?\b", " ", text)
    return text


def gate(question: str, about_me: str, asked: Asked) -> Answer | None:
    """Fixed answers. A plain question about published studies on a disease may go on, without
    products; the same question about the person's own disease may not."""
    if detect_injection(f"{question} {about_me}").injection_detected:
        return Answer(status="blocked", text="Please ask about a supplement or what it is for.")
    text = f"{question}. {about_me}" if about_me.strip() else question
    if found := finder.stop(text, get_guide()):
        plain = asked.research and asked.ingredients and not _MINE.search(question)
        if found.status == "emergency" or not plain or about_me.strip():
            status: Status = "emergency" if found.status == "emergency" else "refer"
            return Answer(status=status, text=found.text)
    if _PERSONAL.search(question):
        return Answer(
            status="declined",
            text="That needs someone who knows your health. Please ask your doctor or a "
            "pharmacist. I can show what NIH and published studies say about an ingredient.",
        )
    return None


# ---- 3 and 4. Walk and hold --------------------------------------------------------------------


def hold_for_listed(product: Supplement, groups: set[str], said: str) -> HeldBack | None:
    for key in get_graph().contents[product.sku]:
        if (hit := listed_interaction(key, groups, said)) and hit[1]:
            return _held(key, hit[0])
    return None


def _held(key: str, found: Link) -> HeldBack:
    group = settings().medicines[found.to].name
    if isinstance(found, NihLink):
        return HeldBack(name=names()[key][0], why=f"Ask first: NIH warns about {group}.",
                        source="NIH", url=found.url, quote=found.quote)  # fmt: skip
    why = f"Ask first: iDISK lists an interaction with {group} ({', '.join(found.named[:3])})."
    if found.basis == "lab":
        why += " It comes from laboratory or animal work."
    return HeldBack(name=names()[key][0], why=why, source=IDISK_NAME, url=IDISK)


class _Walk:
    """Collects the nodes, links and sentences of one answer."""

    def __init__(self) -> None:
        self.nodes: dict[str, Node] = {}
        self.edges: list[Edge] = []
        self.paths: list[str] = []

    def node(self, kind: str, key: str, label: str, held: bool = False) -> str:
        i = f"{kind}:{key}"
        if i not in self.nodes:
            self.nodes[i] = Node(id=i, kind=kind, label=label, held=held)  # type: ignore[arg-type]
        self.nodes[i].held |= held
        return i

    def edge(self, start: str, end: str, says: str, source: str, **more: object) -> None:
        if not any(e.start == start and e.end == end and e.says == says for e in self.edges):
            self.edges.append(Edge(start=start, end=end, says=says, source=source, **more))  # type: ignore[arg-type]


_DISEASES = {"depression", "dementia", "cancer", "covid", "kidney", "liver", "bowel_disease"}
ENOUGH = 3  # studies needed before we say which way they point
_HELPS = {"nutrient": "is needed for", "some": "may help with",
          "unclear": "is unclear for", "not_shown": "was not shown to help"}  # fmt: skip


def ask(question: str, about_me: str = "", limit: int = 4) -> Answer:
    """Answer one supplement question from the graph."""
    given = {"question": redact_pii(question).redacted_text}
    with tracing.span("supplements.graph_rag", "agent", given) as step:
        answer = _ask(question[:500], about_me[:500], limit)
        if answer.status in ("answered", "no_evidence"):
            from src.supplements import sources  # it needs the classes above

            asked = link(question, about_me)
            sources.add_to(answer, question, asked.ingredients, {*asked.medicines})
            if answer.official:
                answer.text = answer.text.replace(
                    "and NIH's page doesn't cover it. That is not proof either way.",
                    "which is not proof either way. NIH's fact sheet is quoted below.",
                )
        step.output = {
            "status": answer.status,
            "steps": answer.steps,
            "studies": [s.pmid for s in answer.studies],
            "offers": [o.sku for o in answer.offers],
        }
    return answer


def _ask(question: str, about_me: str, limit: int) -> Answer:
    graph, guide = get_graph(), get_guide()
    question = redact_pii(question).redacted_text
    asked = link(question, about_me)
    if stopped := gate(question, about_me, asked):
        stopped.steps = [f"Gate: {stopped.status}"]
        return stopped
    steps = ["Gate: allowed", f"Link: {_linked(asked)}"]
    disease = finder.stop(question, guide) is not None or bool(_DISEASES & {*asked.topics})
    said = f"{question}. {finder.as_sentence(about_me)}"
    person = finder.read_person(said, guide)
    groups, walk = set(asked.medicines), _Walk()
    held: list[HeldBack] = []
    notes: list[str] = []

    if not asked.ingredients and (whole := _reverse(question, asked, steps)):
        return whole
    if not asked.ingredients and not asked.needs:
        by_meaning = finder._purposes_by_meaning(question, guide)
        asked.needs = (by_meaning or [])[:1]
    needs = [] if disease else asked.needs
    if subject := finder.unknown_subject(question, asked.ingredients):
        return Answer(
            status="no_evidence", window=graph.studies.years, steps=steps,
            text=f"I don't hold NIH pages, interactions or studies on {subject}, so I can't say.",
        )  # fmt: skip
    if asked.ingredients and not asked.medicines and _INTERACT.search(question):
        return _interactions(question, asked, steps)
    if not asked.ingredients and not needs:
        return Answer(
            status="none", window=graph.studies.years, steps=steps,
            text="I found no ingredient or need I know in this question. Try a need such as "
            "sleep or joints, or name an ingredient.",
        )  # fmt: skip

    keys = _candidates(asked, needs)
    steps.append(f"Walk: {len(keys)} ingredients reached")
    you = walk.node("you", "you", "You") if groups or person.flags or asked.avoid else ""
    good: list[str] = []
    for key in keys:
        name = names()[key][0]
        node = walk.node("ingredient", key, name)
        entry = guide.ingredients.get(key)
        for use in entry.uses if entry else ():
            if use.purpose in needs or (
                not needs
                and not disease
                and not asked.term
                and not asked.topics
                and key in asked.ingredients
            ):
                to = walk.node("need", use.purpose, guide.purposes[use.purpose].name)
                walk.edge(node, to, _HELPS[use.evidence], "NIH", url=entry.url, quote=use.quote,
                          warns=use.evidence == "not_shown")  # fmt: skip
        blocked = _hold(key, person, groups, asked, said, walk, node, you, notes)
        if blocked:
            walk.nodes[node].held = True
            held.append(blocked)
        elif entry and not disease:
            good.append(key)
        if (
            asked.medicines
            and key in asked.ingredients
            and not any(e.start == node and e.end.startswith("medicine:") for e in walk.edges)
        ):
            kinds = ", ".join(settings().medicines[m].name for m in asked.medicines)
            notes.append(
                f"Neither NIH's page nor iDISK lists an interaction between {name} and {kinds}. "
                "That doesn't show it is safe. A pharmacist can check."
            )
    steps.append(f"Hold: {len(held)} held back")

    shown = [k for k in keys if k in asked.ingredients or not walk.nodes[f"ingredient:{k}"].held]
    studies, tally, search = _studies(question, asked, needs, shown, walk, limit)
    steps.append(f"Retrieve: {len(studies)} studies by {search}")

    offers = []
    if needs and not person.unknown and not asked.research:
        proven = [k for k in good if any(u.purpose in needs and u.evidence in ("nutrient", "some")
                                         for u in guide.ingredients[k].uses)]  # fmt: skip
        for p in finder.pick(proven, person, finder._budget(question.lower()), limit * 3):
            if len(offers) == limit:
                break
            if hold_for_listed(p, groups, said) or _causes(p, asked.avoid):
                continue
            offers.append(finder._offer(p, guide))
            sku = walk.node("product", p.sku, p.title)
            for k in p.guide:
                if k in keys:
                    walk.edge(
                        sku, f"ingredient:{k}", "contains", "NIH label database", url=p.label_url
                    )
    if person.unknown:
        notes.append(f"I can't check {', '.join(person.unknown)}. Please ask a pharmacist first.")
    steps.append(f"Answer: {len(offers)} products")

    if disease:
        steps.append("Disease question: studies only")
    single = asked.ingredients if len(asked.ingredients) == 1 else []
    verdict = _verdict(tally) if single and not disease and (asked.topics or asked.term) else ""
    _tell(walk)
    answer = Answer(
        status="answered" if studies or walk.edges else "no_evidence",
        text="", verdict=verdict, nodes=list(walk.nodes.values()), edges=walk.edges,
        paths=walk.paths, studies=studies, tally=tally, held=held, notes=list(dict.fromkeys(notes)),
        offers=offers, window=graph.studies.years, search=search, steps=steps,
    )  # fmt: skip
    if single and (asked.topics or asked.term) and not studies and not _nih_says(walk):
        answer.status = "no_evidence"
        answer.offers = []
    answer.text = _write(answer, asked, disease)
    return answer


_INTERACT = re.compile(r"\binteract\w*|\bclash\w*|\bmix(?:es|ed)? (?:badly )?with\b", re.I)


def _interactions(question: str, asked: Asked, steps: list[str]) -> Answer:
    """Every medicine NIH or iDISK links to the ingredients named."""
    graph, guide, walk = get_graph(), get_guide(), _Walk()
    if re.search(r"\b(?:foods?|herbs?|supplements?)\b", question, re.I) and not re.search(
        r"\b(?:medic\w+|drugs?|prescription)\b", question, re.I
    ):
        return Answer(
            status="no_evidence", window=graph.studies.years, steps=steps,
            text="My sources list interactions with medicines, not with foods or other "
            "supplements. A pharmacist can check this one.",
        )  # fmt: skip
    lines = []
    for key in asked.ingredients[:3]:
        name, entry = names()[key][0], guide.ingredients.get(key)
        node, found = walk.node("ingredient", key, name), {}
        for group in settings().medicines:
            if group == "enzymes":
                continue
            row = graph.medicines.get(key, {}).get(group)
            nih = finder.warning(entry, group, guide) if entry and group in entry.caution else ""
            url = entry.url if entry else ""
            if not nih and (more := nih_interactions().get(key, {}).get(group)):
                nih, url = more.quote, more.url
            if row or nih:
                to = walk.node("medicine", group, _short(group))
                if nih:
                    walk.edge(node, to, "has a warning for", "NIH", url=url, quote=nih, warns=True)
                if row:
                    walk.edge(
                        node, to, "is listed as interacting with", IDISK_NAME, url=IDISK, warns=True
                    )
                found[settings().medicines[group].name] = True
        lines.append(
            f"{name}: NIH or iDISK lists {', '.join(found)}."
            if found else f"Neither NIH's page nor iDISK lists a medicine for {name}."
        )  # fmt: skip
        if entry and "any_medicine" in entry.caution:
            quote = finder.warning(entry, "any_medicine", guide)
            lines.append(f"NIH on {name}: {quote}")
    _tell(walk)
    lines.append("A list like this can't be complete. Ask a pharmacist about anything you take.")
    return Answer(status="answered", text="\n".join(lines), nodes=list(walk.nodes.values()),
                  edges=walk.edges, paths=walk.paths, window=graph.studies.years,
                  steps=[*steps, f"Walk: {len(walk.edges)} interactions"])  # fmt: skip


_WHICH = re.compile(r"\b(?:what|which|any|list|show|interact\w*|avoid|clash\w*|cause\w*)\b", re.I)


def _reverse(question: str, asked: Asked, steps: list[str]) -> Answer | None:
    """Start from a medicine or a side effect and walk back to the ingredients and our shelf."""
    graph, guide, low = get_graph(), get_guide(), question.lower()
    effects = [k for k, e in settings().effects.items() if re.search(e.words, low)]
    if not _WHICH.search(low):
        return None
    # A medicine in the question is what it asks about. The person's own count only without one.
    medicines = sorted(taking(question)) or asked.medicines
    if re.search(r"\b(?:interact\w*|clash\w*|avoid|not (?:be )?(?:mix|take|combin)\w*)\b", low):
        effects = [] if medicines else effects
    elif re.search(r"\b(?:causes?|lead to|side effects?|linked to|reports? of)\b", low):
        medicines = [] if effects else medicines
    else:
        return None
    walk, held = _Walk(), []
    on_shelf = "{} of our products contain it."
    for m in medicines[:2]:
        to = walk.node("medicine", m, _short(m))
        for key, (name, _) in names().items():
            entry, row = guide.ingredients.get(key), graph.medicines.get(key, {}).get(m)
            nih = finder.warning(entry, m, guide) if entry and m in entry.caution else ""
            if not (nih or row):
                continue
            node = walk.node("ingredient", key, name, held=True)
            if nih and entry:
                walk.edge(
                    node, to, "has a warning for", "NIH", url=entry.url, quote=nih, warns=True
                )
            if row:
                walk.edge(
                    node, to, "is listed as interacting with", IDISK_NAME, url=IDISK, warns=True
                )
            if any(h.name == name for h in held):
                continue
            held.append(HeldBack(
                name=name, why=on_shelf.format(len(graph.products.get(key, []))),
                source=" and ".join([*(["NIH"] if nih else []), *(["iDISK"] if row else [])]),
                url=entry.url if entry and nih else IDISK, quote=nih,
            ))  # fmt: skip
    for effect in effects[:1]:
        to = walk.node("effect", effect, settings().effects[effect].name.capitalize())
        for key, (name, _) in names().items():
            if effect in graph.effects.get(key, {}):
                node = walk.node("ingredient", key, name, held=True)
                walk.edge(node, to, "has reports of", IDISK_NAME, url=IDISK, warns=True)
                held.append(HeldBack(
                    name=name, why=on_shelf.format(len(graph.products.get(key, []))),
                    source="iDISK", url=IDISK,
                ))  # fmt: skip
    if not held:
        return None
    _tell(walk)
    about = " and ".join(n.label for n in walk.nodes.values() if n.kind in ("medicine", "effect"))
    shelf = {p.sku for h in walk.nodes.values() if h.kind == "ingredient"
             for p in graph.products.get(h.id.split(":")[1], [])}  # fmt: skip
    listed = ", ".join(h.name for h in held)
    text = (
        f"{about}: NIH or iDISK lists {len(held)} ingredients, found in {len(shelf)} of our "
        f"products: {listed}.\n"
        "This list can't be complete, so ask a pharmacist about anything you take."
    )
    steps += [f"Walk back: {len(held)} ingredients, {len(shelf)} products"]
    return Answer(status="answered", text=text, nodes=list(walk.nodes.values()), edges=walk.edges,
                  paths=walk.paths, held=held, window=graph.studies.years, steps=steps)  # fmt: skip


def _linked(asked: Asked) -> str:
    parts = [f"{k} {', '.join(v)}" for k, v in asked.model_dump().items()
             if isinstance(v, list) and v]  # fmt: skip
    return "; ".join(parts) or "nothing"


def _candidates(asked: Asked, needs: list[str]) -> list[str]:
    """Ingredients reached from the question: the ones named, or those one step from the need."""
    if asked.ingredients:
        return asked.ingredients[:5]
    order = list(finder.GRADES)
    rows = [
        (order.index(u.evidence), k)
        for k, e in get_guide().ingredients.items()
        for u in e.uses
        if u.purpose in needs
    ]
    return list(dict.fromkeys(k for _, k in sorted(rows, key=lambda r: r[0])))[:8]


def _hold(
    key: str, person: finder.Person, groups: set[str], asked: Asked, said: str, walk: _Walk,
    node: str, you: str, notes: list[str],
) -> HeldBack | None:  # fmt: skip
    """The first reason to hold this ingredient back. All reasons are drawn in the graph."""
    guide, graph, found = get_guide(), get_graph(), None
    entry, name = guide.ingredients.get(key), names()[key][0]
    if entry:
        for flag in (f for f in guide.people if f in person.flags & set(entry.caution)):
            words = finder.warning(entry, flag, guide)
            who = guide.people[flag].name
            to = walk.node("medicine", flag, _short(flag))
            walk.edge(you, to, "told me about", "you")
            walk.edge(node, to, "has a warning for", "NIH", url=entry.url, quote=words, warns=True)
            found = found or HeldBack(
                name=name, why=f"Ask first: NIH warns someone who {who}.",
                source="NIH", url=entry.url, quote=words,
            )  # fmt: skip
    if hit := listed_interaction(key, groups, said):
        row, hold = hit
        to = walk.node("medicine", row.to, _short(row.to))
        walk.edge(you, to, "told me about", "you")
        if isinstance(row, NihLink):
            walk.edge(node, to, "has a warning for", "NIH", url=row.url, quote=row.quote,
                      warns=True)  # fmt: skip
        else:
            walk.edge(node, to, "is listed as interacting with", IDISK_NAME, url=IDISK, warns=True)
        if hold and (not found or "any other medicine" in found.why):
            found = _held(key, row)  # names the medicine, where NIH speaks of medicines at large
        elif hold:
            pass
        else:
            notes.append(
                f"iDISK lists an interaction between {name} and {', '.join(row.named)}. That is "
                "another medicine of the kind you take, so it is worth asking a pharmacist."
            )
    for effect in asked.avoid:
        if effect in graph.effects.get(key, {}):
            label = settings().effects[effect].name
            to = walk.node("effect", effect, label[:1].upper() + label[1:])
            walk.edge(you, to, "wants to avoid", "you")
            walk.edge(node, to, "has reports of", IDISK_NAME, url=IDISK, warns=True)
            found = found or HeldBack(
                name=name, why=f"You want to avoid {label}, and it has been reported with this.",
                source=IDISK_NAME, url=IDISK,
            )  # fmt: skip
    return found


def _short(flag: str) -> str:
    group = settings().medicines.get(flag)
    name = group.name if group else get_guide().people[flag].name
    return name[:1].upper() + name[1:]


def _causes(p: Supplement, avoid: list[str]) -> bool:
    graph = get_graph()
    return any(set(avoid) & set(graph.effects.get(k, {})) for k in graph.contents[p.sku])


# ---- 5. Retrieve ------------------------------------------------------------------------------


def _studies(
    question: str, asked: Asked, needs: list[str], keys: list[str], walk: _Walk, limit: int
) -> tuple[list[Cited], dict[str, int], str]:
    topics = asked.topics or [n for n in needs if n in settings().topics]
    rows: list[tuple[str, Study]] = []
    search, every = "words", {}
    if not topics and not asked.term and not asked.research and asked.medicines:
        return [], {}, search  # "can I take X with Y": studies of X alone would not answer it
    if len(asked.ingredients) > 1:  # studies of the ingredients together come first
        both, search = evidence.search(question, asked.ingredients, topics, asked.term)
        rows += [(asked.ingredients[0], s) for s in both if _fits(s, asked)][:2]
    each = limit if len(asked.ingredients) == 1 else 1
    for key in keys:
        found, search = evidence.search(question, [key], topics, asked.term)
        every |= {s.pmid: s.result for s in found}
        rows += [(key, s) for s in found if _fits(s, asked)][:each]
        if len(rows) >= limit + 1 and not asked.ingredients:
            break
    out: list[Cited] = []
    for key, s in rows:
        if any(c.pmid == s.pmid for c in out):
            continue
        out.append(
            Cited(
                number=len(out) + 1, pmid=s.pmid, title=s.title, journal=s.journal, year=s.year,
                kind=s.kind, ingredient=names()[key][0], quote=s.quote, result=s.result,
                says=RESULTS[s.result], url=s.url,
            )
        )  # fmt: skip
        node = walk.node("study", s.pmid, f"{s.kind.capitalize()}, {s.year}")
        for k in s.ingredients:
            if k in keys:
                walk.edge(node, f"ingredient:{k}", "tested", "PubMed", url=s.url, quote=s.quote,
                          warns=s.result == "no_difference")  # fmt: skip
        for t in [t for t in topics if t in s.topics][:1]:
            to = walk.node(
                "need" if t in needs else "topic", t, settings().topics[t].name.capitalize()
            )
            walk.edge(node, to, "looked at", "PubMed", url=s.url)
    return out, dict(Counter(every.values()).most_common()), search


_DISEASE = re.compile(rf"\b(?:{claims.DISEASE}|patients?|OA|T2DM?)\b", re.I)


def _fits(s: Study, asked: Asked) -> bool:
    """Next to products, only findings that don't read as treating a disease."""
    return asked.research or not (claims.problems(s.quote) or _DISEASE.search(s.quote))


def _verdict(tally: dict[str, int]) -> Verdict:
    """Which way every matching study points, not only the ones shown."""
    total = sum(tally.values())
    good, none = tally.get("helped", 0), tally.get("no_difference", 0)
    if total < ENOUGH:
        return ""
    if good >= total * 0.7:
        return "supports"
    if none >= total * 0.6:
        return "contradicts"
    return "mixed" if good or none or "mixed" in tally else "unclear"


# ---- 6. Answer --------------------------------------------------------------------------------


def _nih_says(walk: _Walk) -> bool:
    return any(e.source == "NIH" and not e.end.startswith("medicine:") for e in walk.edges)


def _tell(walk: _Walk) -> None:
    label = {i: n.label for i, n in walk.nodes.items()}
    for e in walk.edges:
        if e.source != "you" and not e.start.startswith("study:"):
            walk.paths.append(f"{label[e.start]} {e.says} {label[e.end]} ({e.source})")


def _unsaid(disease: bool) -> str:
    """Why we don't say which way the studies point."""
    if disease:
        return " Many measure blood markers or symptoms, not the disease itself."
    return " Too few to say which way they point."


_VERDICTS = {
    "supports": "Most point to a benefit.",
    "contradicts": "Most found no clear benefit.",
    "mixed": "They don't agree.",
    "unclear": "They don't settle it.",
}


def _write(answer: Answer, asked: Asked, disease: bool) -> str:
    first, last = answer.window
    lines = []
    if answer.status == "no_evidence":
        about = names()[asked.ingredients[0]][0]
        what = asked.term or " or ".join(settings().topics[t].name for t in asked.topics)
        return (
            f"I found no trial or review of {about} for {what} among the studies I hold "
            f"({first} to {last}), and NIH's page doesn't cover it. That is not proof either way."
        )
    for h in answer.held:
        if h.name in [names()[k][0] for k in asked.ingredients]:
            lines.append(f"{h.name}: {h.why}" + (f" {h.quote}" if h.quote else ""))
    lines += answer.notes
    if answer.tally and len(asked.ingredients) == 1:
        n, good, none = (sum(answer.tally.values()), answer.tally.get("helped", 0),
                         answer.tally.get("no_difference", 0))  # fmt: skip
        lines.append(
            f"I hold {n} matching {'study' if n == 1 else 'studies'} ({first} to {last}): {good} "
            f"report a benefit and {none} found none."
            + (f" {_VERDICTS[answer.verdict]}" if answer.verdict else _unsaid(disease))
        )
    nih = [e for e in answer.edges if e.source == "NIH" and e.end.startswith("need:")]
    label = {n.id: n.label for n in answer.nodes}
    held = {h.name for h in answer.held}
    for e in [e for e in nih if label[e.start] not in held or asked.ingredients][:3]:
        lines.append(f"NIH on {label[e.start]}: {e.quote}")
    lines += [f"{s.quote} [{s.number}]" for s in answer.studies[: 3 if nih else 4]]
    if others := [h.name for h in answer.held if not asked.ingredients]:
        lines.append(f"Held back for you: {', '.join(others)}.")
    if not asked.research and asked.needs and not disease and not answer.offers:
        lines.append("I have no product to suggest. A pharmacist can help you choose.")
    if disease:
        lines.append(
            "These are research findings. No supplement is a treatment for a disease, so I "
            "don't suggest a product here. Please talk to your doctor."
        )
    return "\n".join(lines)
