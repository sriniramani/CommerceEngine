"""The supplement graph: what it links, what it says, and what it must keep apart."""

import re

import numpy as np
import pytest

from evals.supplements import graph as graded
from src import basket
from src.security import pii_redactor
from src.supplements import evidence, finder, graph_build
from src.supplements.graph import (
    get_graph,
    is_kind,
    listed_interaction,
    names,
    result_of,
    settings,
    taking,
    topics_in,
)
from src.supplements.graph_rag import _verdict, ask, link
from src.supplements.graph_view import draw
from src.supplements.models import get_guide, get_inventory
from src.ui.tabs.supplement_finder import explore


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    monkeypatch.delenv(finder.KEY, raising=False)


# ---- The data ---------------------------------------------------------------------------------


def test_every_link_starts_and_ends_at_something_we_know():
    g, config = get_graph(), settings()
    for rows, ends in (
        (g.links.medicines, config.medicines),
        (g.links.effects, config.effects),
        (g.links.listed_for, get_guide().purposes),
    ):
        assert rows and all(r.of in names() and r.to in ends for r in rows)
    for s in g.studies.studies:
        assert s.ingredients and set(s.ingredients) <= set(names())
        assert s.topics and set(s.topics) <= set(config.topics)


def test_groups_without_words_of_their_own_use_the_guides():
    people = get_guide().people
    for key, group in settings().medicines.items():
        assert group.words or key in people or key == "enzymes", key


def test_studies_name_their_ingredient_and_quote_one_short_sentence():
    seen = set()
    for s in get_graph().studies.studies:
        assert re.fullmatch(r"\d+", s.pmid) and s.pmid not in seen
        seen.add(s.pmid)
        assert 40 <= len(s.quote) <= graph_build.LONGEST and s.year >= graph_build.FIRST_YEAR
        for key in s.ingredients:
            assert graph_build.named_in(s.title, names()[key][1]), s.title
        assert "retract" not in s.title.lower()


def test_none_of_idisks_text_is_stored():
    """Its descriptions are the text of another organization's pages. Only names are kept."""
    for row in (*get_graph().links.medicines, *get_graph().links.effects):
        assert set(row.model_dump()) == {"of", "to", "named", "basis"}
        assert all(len(n) < 60 for n in row.named)


# ---- Reading a conclusion ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("quote", "result"),
    [
        ("Zinc shortened colds by two days.", "helped"),
        ("Zinc did not shorten colds.", "no_difference"),
        ("There was no significant difference between garlic and placebo.", "no_difference"),
        ("Garlic lowered LDL but had no effect on triglycerides.", "mixed"),
        ("Q10 lowered glucose, but not insulin.", "mixed"),
        ("Ginger may help, but more research is needed.", "unclear"),
        ("Vitamin A increased the risk of fractures.", "unclear"),
        ("No serious adverse events were seen.", "unclear"),
        ("There is a lack of high-quality evidence that sage improves memory.", "unclear"),
    ],
)
def test_what_a_sentence_says(quote, result):
    assert result_of(quote) == result


def test_a_topic_is_not_found_in_a_lookalike():
    assert "stress" not in topics_in("markers of oxidative stress")
    assert "colds" not in topics_in("cold water immersion")
    assert "prostate" not in topics_in("prostate cancer")


def test_direction_needs_enough_studies():
    assert _verdict({"helped": 2}) == ""
    assert _verdict({"helped": 8, "no_difference": 1}) == "supports"
    assert _verdict({"helped": 3, "no_difference": 3}) == "mixed"
    assert _verdict({"no_difference": 4, "helped": 1}) == "contradicts"
    assert _verdict({"unclear": 5}) == "unclear"


# ---- Search -----------------------------------------------------------------------------------


def test_fusion_rewards_agreement():
    assert evidence.fuse([1, 2, 3], [2, 3, 1])[0] == 2
    assert evidence.fuse([5]) == [5]


def test_a_study_of_another_plant_is_never_an_answer():
    for key in ("ginkgo", "ashwagandha", "psyllium"):
        for s in evidence.search(f"Is {key} good for sleep?", link(key).ingredients, [])[0]:
            assert set(link(key).ingredients) <= set(s.ingredients)
    found, _ = evidence.search("Is psyllium effective for cholesterol?", ["fiber"], [])
    assert found and all("psyllium" in s.title.lower() for s in found)


def test_search_works_without_the_network(monkeypatch):
    monkeypatch.setenv(finder.KEY, "x")

    def fail(_):
        raise ConnectionError

    monkeypatch.setattr(evidence, "embed", fail)
    evidence._embedded.cache_clear()
    found, how = evidence.search("ashwagandha for stress", ["ashwagandha"], ["stress"])
    assert found and how == "words"


def test_meaning_changes_the_order_but_not_what_counts(monkeypatch):
    monkeypatch.setenv(finder.KEY, "x")
    rng = np.random.default_rng(1)
    monkeypatch.setattr(evidence, "_embedded", lambda q: rng.random(512, dtype=np.float32))
    a, how = evidence.search("zinc for colds", ["zinc"], ["colds"])
    monkeypatch.delenv(finder.KEY)
    b, _ = evidence.search("zinc for colds", ["zinc"], ["colds"])
    assert how == "meaning and words" and {s.pmid for s in a} == {s.pmid for s in b}


# ---- Answers ----------------------------------------------------------------------------------


def test_graded_questions():
    import yaml

    cases = yaml.safe_load(graded.QUESTIONS.read_text(encoding="utf-8"))
    assert len(cases) >= 35
    assert not {c["q"]: bad for c in cases if (bad := graded.score(c)[0])}


NEEDS = [p.name.lower() for p in get_guide().purposes.values()]
LIVES = ["", "warfarin", "metformin", "sertraline", "atorvastatin", "levothyroxine",
         "allergic to shellfish"]  # fmt: skip


@pytest.mark.parametrize("about", LIVES)
def test_these_hold_for_every_need(about):
    g, groups = get_graph(), taking(finder.as_sentence(about))
    for need in NEEDS:
        a = ask(f"something for {need}", about)
        assert not graded.always(a, about), need
        for o in a.offers:
            for key in g.contents[o.sku]:
                hit = listed_interaction(key, groups, about)
                assert not (hit and hit[1]), (need, about, o.title)


def test_the_finder_and_the_graph_hold_back_the_same_medicine_risks():
    f = finder.find("something for memory", "metformin", use_model=False)
    assert "Ginkgo" in {h.name for h in f.held}
    assert not any("Ginkgo" in o.title for o in f.offers)


def test_another_medicine_of_the_same_kind_is_a_note_and_not_a_stop():
    a = ask("vitamin D for bones", "rosuvastatin")
    assert a.offers and "Atorvastatin" in a.text
    b = ask("vitamin D for bones", "atorvastatin")
    assert not b.offers and b.held[0].name == "Vitamin D"
    assert is_kind("Statins") and not is_kind("Atorvastatin")


def test_a_need_shows_no_disease_finding_next_to_products():
    a = ask("turmeric for joints")
    assert a.offers and not any(re.search("arthritis|patients", s.quote) for s in a.studies)
    b = ask("Is turmeric effective for joints?")
    assert b.studies and not b.offers


def test_counts_cover_every_matching_study_and_not_only_those_shown():
    a = ask("Is vitamin D effective for bones?")
    assert sum(a.tally.values()) > len(a.studies)
    assert f"I hold {sum(a.tally.values())} matching studies" in a.text


def test_unknown_remedies_lead_nowhere_in_either_place():
    for q in ("Is snake skin good for sleep?", "Does moon dust help with stress?"):
        assert ask(q).status == "no_evidence" and not ask(q).offers
        assert finder.find(q, use_model=False).status == "none"
    assert finder.find("Is there anything good for sleep?", use_model=False).offers


def test_basket_uses_the_listed_interactions():
    ginkgo = next(p for p in get_inventory().products if p.guide == ["ginkgo"] and p.in_stock)
    alone = basket.check([ginkgo.sku])
    told = basket.check([ginkgo.sku], "I take metformin")
    assert alone.verdict == "ok" and told.verdict == "ask"
    assert any("iDISK lists an interaction" in p.text for p in told.problems)


def test_personal_details_are_not_kept():
    a = ask("My name is Jane Roe, 555-123-4567. Is zinc effective for colds?")
    assert "555-123-4567" not in a.model_dump_json()
    assert pii_redactor.redact_pii("555-123-4567").redacted_text != "555-123-4567"


# ---- What people see --------------------------------------------------------------------------


def test_picture_is_escaped_and_draws_only_real_links():
    a = ask("something for joints", "metformin")
    a.nodes[0].label = "<script>alert(1)</script>"
    svg = draw(a)
    assert svg.startswith("<svg") and "<script>" not in svg and svg.count("<rect") <= len(a.nodes)
    assert draw(ask("how much zinc should I take")) == ""


def test_long_lists_are_cut_in_the_picture_and_whole_in_the_text():
    text, picture, sources = explore("what supplements interact with blood thinners?", "")
    assert "more, listed below" in picture and "Ginkgo" in text and "iDISK" in sources
    assert explore(" ", "") == ("Type a question.", "", "")


def test_reading_an_article_leaves_out_what_does_not_belong():
    import xml.etree.ElementTree as ET

    def article(title, kind="Randomized Controlled Trial", year="2020Jan"):
        return ET.fromstring(
            f"<PubmedArticle><MedlineCitation><PMID>1</PMID><Article><Journal><ISOAbbreviation>J"
            f"</ISOAbbreviation><JournalIssue><PubDate>{year}</PubDate></JournalIssue></Journal>"
            f"<ArticleTitle>{title}</ArticleTitle><Abstract><AbstractText Label='CONCLUSIONS'>"
            f"Zinc helped.</AbstractText></Abstract><PublicationTypeList><PublicationType>{kind}"
            "</PublicationType></PublicationTypeList></Article></MedlineCitation></PubmedArticle>"
        )

    assert graph_build.read_article(article("Zinc for colds"))["year"] == 2020
    assert graph_build.read_article(article("Zinc cream for skin")) is None
    assert graph_build.read_article(article("Zinc in broilers")) is None
    assert graph_build.read_article(article("Zinc for colds", "Retracted Publication")) is None
    assert graph_build.basis("In vitro studies suggest") == "lab"
    assert graph_build.basis("Bleeding was reported in a patient") == "people"
    assert graph_build.basis("") == ""


def test_a_question_about_one_medicine_ignores_the_persons_other_medicines():
    question = "What supplements interact with blood thinners?"
    alone, with_metformin = ask(question), ask(question, "I take metformin")
    assert [h.name for h in with_metformin.held] == [h.name for h in alone.held]
    own = ask("What supplements interact with my medicines?", "I take metformin")
    assert "Diabetes" in own.text and "Blood thinners" not in own.text


def test_two_medicines_list_each_ingredient_once_and_name_both():
    found = ask("What interacts with warfarin and metformin?")
    names = [h.name for h in found.held]
    assert len(names) == len(set(names))
    assert "Blood thinners and Diabetes medicines" in found.text
