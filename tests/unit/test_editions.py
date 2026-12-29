"""California rules and the personalized catalog: selection, warnings, and a hard-to-fool critic."""

import re
from datetime import date

import pytest
from pydantic import ValidationError

from src.catalog.store import get_catalog
from src.safety import california
from src.safety.registry import get_registry
from src.studio import editions
from src.studio.care_card import CardCopy
from src.studio.editions import Audience, UnknownPreferenceError, create_edition, review

PRESETS = [Audience(**p) for p in editions.config()["presets"]]


@pytest.fixture(scope="module")
def registry():
    return get_registry(get_catalog())


def shown(edition):
    for section in edition.sections:
        for pick in section.picks:
            yield pick.item_number
            yield from (a.item_number for a in pick.alternatives)


def test_warning_text_is_the_regulation_wording(registry):
    assert california.warning_text(registry.contents("1095")) == (
        "This product can expose you to aspirin, which is known to the State of California to "
        "cause birth defects or other reproductive harm. For more information go to "
        "www.P65Warnings.ca.gov."
    )
    assert "to cause cancer." in california.warning_text(registry.contents("2426"))


def test_only_listed_ingredients_get_a_warning(registry):
    warned = {
        p.item_number
        for p in registry.catalog.products
        if california.warning_text(registry.contents(p.item_number))
    }
    listed = set(california.california()["prop65"])
    expected = {p.item_number for n in listed for p in registry.items_with(n)}
    assert warned == expected
    # Neomycin is listed for internal use only, and these go on the skin.
    assert not {"1014", "1326"} & warned


@pytest.mark.parametrize(
    ("born", "today", "age"),
    [
        (date(2008, 12, 30), date(2026, 12, 29), 17),
        (date(2008, 12, 29), date(2026, 12, 29), 18),
        (date(2008, 2, 29), date(2026, 2, 28), 17),
    ],
)
def test_age(born, today, age):
    assert california.age_on(born, today) == age


@pytest.mark.parametrize("audience", PRESETS, ids=lambda a: a.name)
def test_presets_pass_the_critic(audience, registry):
    made = create_edition(audience, registry)
    assert made.approved, made.history[-1].revision_notes
    assert not made.edition.empty_needs
    assert editions.edition_pdf(made.edition, registry.catalog).startswith(b"%PDF")


@pytest.mark.parametrize("audience", PRESETS, ids=lambda a: a.name)
def test_a_different_ingredient_is_really_different(audience, registry):
    for section in create_edition(audience, registry).edition.sections:
        for pick in section.picks:
            mine = {i.base for i in registry.contents(pick.item_number).ingredients}
            for a in pick.alternatives:
                other = {i.base for i in registry.contents(a.item_number).ingredients}
                if a.kind == "Different active ingredient":
                    assert other and not mine & other
                if a.kind == "Same active ingredient":
                    assert other == mine


def test_preferences_hold_for_alternatives_too(registry):
    audience = Audience(
        name="Careful pilots", needs=["pain", "allergy", "cough_cold"], avoid=["aspirin"],
        non_drowsy=True, pilots=True, max_price=12,
    )  # fmt: skip
    edition = create_edition(audience, registry).edition
    numbers = list(shown(edition))
    assert numbers
    for number in numbers:
        contents = registry.contents(number)
        for i in contents.ingredients:
            assert not {"nsaid", "sedating"} & set(i.classes)
            assert i.faa != "no_go" or contents.topical
        assert registry.catalog.get(number).price_cents <= 1200
    assert all(x.reasons for x in edition.left_out)


def test_unlisted_nasal_stimulant_is_not_offered_to_pilots(registry):
    edition = create_edition(PRESETS[0], registry).edition
    assert "1922" not in list(shown(edition))
    assert "1922" in {x.item_number for x in edition.left_out}


@pytest.mark.parametrize("wish", ["gluten", "red dye", "<script>"])
def test_says_so_when_a_preference_cannot_be_checked(wish, registry):
    with pytest.raises(UnknownPreferenceError, match="active ingredients only"):
        create_edition(Audience(name="Anyone", needs=["pain"], avoid=[wish]), registry)


def test_impossible_and_unknown_requests(registry):
    with pytest.raises(UnknownPreferenceError, match="No catalog item"):
        create_edition(Audience(name="Anyone", needs=["pain"], max_price=0.5), registry)
    with pytest.raises(UnknownPreferenceError, match="Not a topic"):
        create_edition(Audience(name="Anyone", needs=["surgery"]), registry)
    with pytest.raises(ValidationError):
        Audience(name="Anyone", needs=["pain"], member_id="HS123")


def test_audience_name_is_escaped(registry):
    made = create_edition(Audience(name="<img src=x onerror=a>", needs=["cuts"]), registry)
    assert "<img src=x" not in made.html


def tamper(page, change):
    return {
        "price": lambda: page.replace("$25.00", "$2.50"),
        "ingredient hidden": lambda: re.sub(r"<li>nicotine</li>", "<li></li>", page),
        "warning removed": lambda: re.sub(r'<p class="warning">.*?</p>', "", page, count=1),
        "warning reworded": lambda: page.replace("can expose you", "might expose you", 1),
        "invented item": lambda: page.replace('data-item="1372"', 'data-item="9999"'),
        "legal text cut": lambda: page.replace("not medical advice", "medical advice"),
        "empty": lambda: "<html></html>",
    }[change]()


@pytest.mark.parametrize(
    "change",
    ["price", "ingredient hidden", "warning removed", "warning reworded", "invented item",
     "legal text cut", "empty"],
)  # fmt: skip
def test_critic_rejects_a_changed_page(change, registry):
    audience = PRESETS[3]
    made = create_edition(audience, registry)
    page = tamper(made.html, change)
    assert page != made.html
    verdict = review(page, audience, registry, made.edition.copy_text)
    assert verdict.status == "NEEDS_REVISION"
    assert verdict.revision_notes


def test_critic_rejects_an_item_the_audience_avoids(registry):
    made = create_edition(PRESETS[2], registry)  # budget edition: offers ibuprofen and aspirin
    strict = PRESETS[2].model_copy(update={"avoid": ["nsaids"]})
    notes = review(made.html, strict, registry, made.edition.copy_text).revision_notes
    assert "doesn't suit this audience" in notes


def test_writer_gets_notes_and_can_recover(registry):
    seen = []

    def writer(audience, notes):
        seen.append(notes)
        if notes is None:
            return CardCopy(headline="The best free picks", opening="Guaranteed safe for $5.")
        return editions.template_writer(audience, notes)

    made = create_edition(PRESETS[0], registry, writer)
    assert [v.status for v in made.history] == ["NEEDS_REVISION", "APPROVED"]
    assert "must not state numbers" in seen[1]


def test_stops_after_three_failed_rounds(registry):
    bad = CardCopy(headline="Cures pain", opening="Buy now.")
    made = create_edition(PRESETS[0], registry, lambda *_: bad)
    assert len(made.history) == 3 and not made.approved


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("(FDA code 362O9ITL9D)", "(FDA code 0000000000)"),
        ("booklet page 46", "booklet page 47"),
        ("500 mg, 50 ct", "9000 mg, 50 ct"),
        ("The booklet prints its active ingredient", "It is good for everyone"),
        ("<strong>Different active ingredient:", "<strong>Same active ingredient:"),
        ("Do not combine", "Combine"),
        ("Printed in the booklet.", "Printed in the booklet. Contains ibuprofen."),
    ],
)
def test_critic_catches_any_changed_fact(old, new, registry):
    made = create_edition(PRESETS[0], registry)
    page = made.html.replace(old, new)
    if old == "Do not combine":
        page = re.sub(r'<section class="combine">[\s\S]*?</section>', "", made.html)
    assert page != made.html
    verdict = review(page, PRESETS[0], registry, made.edition.copy_text)
    assert verdict.status == "NEEDS_REVISION"


def test_avoiding_a_mix_of_known_and_unknown_is_refused(registry):
    with pytest.raises(UnknownPreferenceError, match="latex"):
        audience = Audience(name="Anyone", needs=["pain"], avoid=["aspirin and latex"])
        create_edition(audience, registry)
