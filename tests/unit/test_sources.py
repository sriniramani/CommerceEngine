"""The collector of official pages: what it may open, what it makes of them, and who uses it."""

import re
import sqlite3
import urllib.error

import pytest

from evals.supplements import sources as graded
from src import basket
from src.supplements import finder, graph_rag, nutrition_rag, sources, sources_build
from src.supplements.graph import nih_interactions, settings
from src.supplements.models import get_inventory
from src.supplements.sources_build import Page, Reader, RefusedError, blocks
from src.ui.tabs.supplement_finder import explore, read_book


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    monkeypatch.delenv(finder.KEY, raising=False)


# ---- What it may open ----------------------------------------------------------------------------

ROBOTS = b"User-agent: *\nDisallow: /private/\nCrawl-delay: 10\n"


class _Site:
    """A site made of a few pages. Records what was asked for and how long we waited."""

    def __init__(self, pages, robots=ROBOTS):
        self.pages, self.asked, self.waits = {"/robots.txt": robots, **pages}, [], []

    def fetch(self, url):
        path = url.split("/", 3)[3]
        self.asked.append(f"/{path}")
        found = self.pages[f"/{path}"]
        if isinstance(found, int):
            raise urllib.error.HTTPError(url, found, "no", None, None)
        return found

    def reader(self, tmp_path, key="nutrition_gov"):
        return Reader(sources.registry()[key], tmp_path, self.fetch, self.waits.append)


GOV = "https://www.nutrition.gov"


@pytest.mark.parametrize("key", [k for k, s in sources.registry().items() if s.use != "read"])
def test_a_site_we_only_link_to_is_never_opened(key, tmp_path):
    with pytest.raises(RefusedError, match="links only"):
        Reader(sources.registry()[key], tmp_path)


def test_only_government_sites_are_read():
    read = [s for s in sources.registry().values() if s.use == "read"]
    assert {h for s in read for h in s.hosts} == {"ods.od.nih.gov", "www.nutrition.gov"}
    assert all(s.license for s in read)
    assert set(sources_build.READERS) == {s.key for s in read}


def test_it_obeys_robots_and_waits_as_long_as_asked(tmp_path):
    site = _Site({"/topics": b"hello", "/private/x": b"secret"})
    reader = site.reader(tmp_path)
    assert reader.read(f"{GOV}/topics", "topics") == "hello"
    assert site.waits == [10]
    with pytest.raises(RefusedError, match="robots"):
        reader.read(f"{GOV}/private/x", "x")
    assert "/private/x" not in site.asked


def test_it_stays_on_the_site(tmp_path):
    with pytest.raises(RefusedError, match="is not on"):
        _Site({}).reader(tmp_path).read("https://examine.com/supplements/", "x")


@pytest.mark.parametrize("code", [401, 403, 429])
def test_a_refusal_stops_it(code, tmp_path):
    site = _Site({"/topics": code})
    with pytest.raises(RefusedError, match=str(code)):
        site.reader(tmp_path).read(f"{GOV}/topics", "topics")
    assert site.asked.count("/topics") == 1


def test_a_page_already_saved_is_not_read_again(tmp_path):
    site = _Site({"/topics": b"hello"})
    for _ in range(2):
        site.reader(tmp_path).read(f"{GOV}/topics", "topics")
    assert site.asked.count("/topics") == 1


def test_it_has_no_way_to_sign_in():
    text = (sources_build.DATABASE.parents[2] / "src/supplements/sources_build.py").read_text(
        encoding="utf-8"
    )
    assert not re.search(r"(?i)password|authorization|set-cookie|HTTPCookieProcessor", text)


# ---- What it makes of a page ---------------------------------------------------------------------

SHEET = """<h2>What is zinc and what does it do?</h2><p>Zinc is a nutrient found in cells.</p>
<table><tr><td>Birth to 6 months</td></tr></table>
<h2>Does zinc interact with medications?</h2><p>Here are some examples:</p>
<ul><li>Quinolone antibiotics might lower how much zinc your body absorbs</li>
<li>Levothyroxine is used to treat thyroid cancer.</li></ul>
<p>Tell your doctor about any medicines you take.</p>
<h2>Where can I find out more about zinc?</h2><p>Ask the NIH library for more pages.</p>"""


def _page():
    return Page("nih_ods", "Zinc", "https://ods.od.nih.gov/z", "2022-10-04", "Consumer",
                blocks(SHEET))  # fmt: skip


def test_sections_become_kinds_and_filler_is_dropped():
    found = sources_build.passages(_page())
    assert [p.kind for p in found] == ["does", "interacts"]
    text = " ".join(p.text for p in found)
    for filler in ("Birth to 6", "some examples", "Tell your doctor", "NIH library"):
        assert filler not in text
    assert "absorbs. Levothyroxine" in text  # one list item does not run into the next


def test_what_a_medicine_treats_is_not_a_medicine():
    text = "Calcium can block levothyroxine, used to treat thyroid cancer."
    assert sources_build.interactions(text, "calcium").keys() == {"thyroid"}
    assert not sources_build.interactions("Levothyroxine is a hormone.", "calcium")


def test_a_rebuild_keeps_the_vectors_of_unchanged_passages(tmp_path):
    out = tmp_path / "s.sqlite"
    sources_build.write([_page()], "2027-01-01", out)
    with sqlite3.connect(out) as db:
        db.execute("INSERT INTO vector VALUES (1, x'00')")
    db.close()
    page = _page()
    page.blocks[1].text = "Quinolone antibiotics changed on this page since last time."
    sources_build.write([page], "2027-02-01", out)
    with sqlite3.connect(out) as db:
        assert db.execute("SELECT passage FROM vector").fetchall() == [(1,)]
    db.close()


# ---- The stored pages ----------------------------------------------------------------------------


def test_the_store_holds_both_sites_and_a_vector_for_every_passage():
    pages = sources.get_pages()
    size = pages.size()
    assert size["page"] > 100 and size["passage"] == size["vector"] > 2500 and size["link"] > 2000
    assert {r["source"] for r in pages.rows("SELECT DISTINCT source FROM page")} == {
        "nih_ods", "nutrition_gov"}  # fmt: skip
    hosts = {r["url"].split("/")[2] for r in pages.rows("SELECT DISTINCT url FROM page")}
    assert hosts == {"ods.od.nih.gov", "www.nutrition.gov"}


def test_subjects_we_always_refer_are_not_stored():
    titles = [r["title"] for r in sources.get_pages().rows("SELECT title FROM page")]
    assert not [t for t in titles if "Pregnancy" in t or "Mitochondrial" in t or "COVID" in t]


def test_every_reviewed_interaction_is_word_for_word_on_its_page():
    pages = sources.get_pages()
    for key, rows in nih_interactions().items():
        for group, x in rows.items():
            assert group in settings().medicines
            text = " ".join(r["text"] for r in pages.rows(
                "SELECT p.text FROM passage p JOIN page g ON g.id = p.page "
                "WHERE lower(g.url) = ? ORDER BY p.id", x.url.lower()))  # fmt: skip
            assert x.quote in text, (key, group)


# ---- Who uses it ---------------------------------------------------------------------------------

PAIRS = [("iron", "levothyroxine"), ("iron", "levodopa"), ("calcium", "lithium"),
         ("calcium", "dolutegravir"), ("iodine", "lisinopril"), ("vitamin_e", "chemotherapy"),
         ("vitamin_d", "hydrochlorothiazide"), ("vitamin_b6", "phenytoin")]  # fmt: skip


@pytest.mark.parametrize(("key", "medicine"), PAIRS)
def test_what_nih_warns_about_is_held_back_everywhere(key, medicine):
    guide = finder.get_guide()
    person = finder.read_person(finder.as_sentence(medicine), guide)
    free = finder.pick([key], finder.Person(), limit=3)
    assert free and not finder.pick([key], person, limit=3)
    only = next(p for p in get_inventory().products if p.guide == [key])
    found = basket.check([only.sku], medicine)
    assert found.verdict != "ok" and any("NIH" in p.text and p.quote for p in found.problems)
    assert not graph_rag.ask(guide.ingredients[key].name, medicine).offers


def test_a_medicine_nih_does_not_name_is_not_held_back():
    person = finder.read_person(finder.as_sentence("amlodipine"), finder.get_guide())
    assert finder.pick(["vitamin_d"], person, limit=3)


def test_a_held_item_shows_nihs_sentence():
    found = finder.find("iron supplement", "levothyroxine")
    iron = next(h for h in found.held if h.name == "Iron")
    assert "reduce this medication" in iron.quote and "ods.od.nih.gov" in iron.url


def test_beside_products_nothing_general_is_quoted():
    for question in ("Something for joints", "Which products contain zinc?", "magnesium"):
        for ask in (graph_rag.ask, nutrition_rag.ask):
            a = ask(question)
            if a.offers:
                assert not a.official and not a.further


def test_the_book_is_silent_and_an_official_page_answers():
    a = nutrition_rag.ask("What does boron do?")
    assert a.status == "answered" and a.official[0].title == "Boron" and not a.quotes
    assert nutrition_rag.BOOK not in a.notice
    assert nutrition_rag.BOOK in nutrition_rag.ask("What blocks iron?").notice
    assert nutrition_rag.ask("How do I change a tire?").status == "no_evidence"


def test_a_stopped_question_gets_no_quotes():
    for question in ("My child swallowed iron pills", "How much vitamin A in pregnancy?"):
        assert not nutrition_rag.ask(question).official
        assert not sources.search(question)["quotes"]


def test_the_screens_show_the_page_and_its_date():
    text = "\n".join(read_book("Can too much zinc be harmful?", ""))
    assert "What official pages say" in text and "ods.od.nih.gov" in text and "reviewed 20" in text
    assert "What official pages say" in "\n".join(explore("What interacts with iron?", ""))


def test_other_sites_are_named_as_links():
    pytest.importorskip("mcp")
    from src.supplements.mcp_server import search_official_pages

    names = {s["name"] for s in search_official_pages("zinc")["other_sites"]}
    assert {"Examine", "ConsumerLab", "iHerb"} <= names


@pytest.mark.parametrize("case", graded.load(), ids=lambda c: c["q"])
def test_the_graded_questions(case):
    assert graded.faults(case) == []
